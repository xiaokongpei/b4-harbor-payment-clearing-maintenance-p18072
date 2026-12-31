from __future__ import annotations

import os
import pathlib
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.db import VirtualClock, connect_db, init_db
from app.dispute_engine import ChargebackDisputeManager
from app.fx_engine import MultiCurrencyFxEngine
from app.legacy_v1 import LegacyV1ClearingService
from app.payout_reconciler import CutoffPayoutReconciler
from app.split_engine import HierarchicalSplitEngine


class MerchantReq(BaseModel):
    merchant_id: str
    name: str
    fee_bps: int = Field(ge=0, le=5000)
    is_active: bool = True


class FxQuoteReq(BaseModel):
    quote_id: str
    currency: str
    rate_micros: int = Field(gt=0)


class SplitRecipient(BaseModel):
    recipient_id: str
    share_bps: int = Field(ge=1, le=9999)


class SplitRuleReq(BaseModel):
    merchant_id: str
    recipients: list[SplitRecipient]


class CaptureReq(BaseModel):
    order_id: str
    idempotency_key: str
    merchant_id: str
    orig_amount_minor: int = Field(gt=0)
    orig_currency: str = "CNY"
    fx_quote_id: str | None = None


class RefundReq(BaseModel):
    refund_id: str
    idempotency_key: str
    order_id: str
    refund_orig_minor: int | None = Field(default=None, gt=0)


class OpenDisputeReq(BaseModel):
    dispute_id: str
    order_id: str
    dispute_cny_cents: int = Field(gt=0)
    dispute_fee_cents: int = Field(default=1500, ge=0)


class EvidenceReq(BaseModel):
    evidence_ref: str


class ResolveDisputeReq(BaseModel):
    outcome: str


class PayoutBatchReq(BaseModel):
    payout_batch_key: str
    party_ids: list[str] | None = None


def create_app(db_path: str | pathlib.Path | None = None, clock: VirtualClock | None = None) -> FastAPI:
    resolved_db = pathlib.Path(db_path or os.environ.get("CLEARING_MAINT_DB", "/tmp/clearing_maint.sqlite3"))
    init_db(resolved_db)
    clk = clock or VirtualClock()

    v1 = LegacyV1ClearingService(resolved_db, clk)
    fx = MultiCurrencyFxEngine(resolved_db, clk)
    splitter = HierarchicalSplitEngine(resolved_db, clk)
    disputes = ChargebackDisputeManager(resolved_db, clk)
    reconciler = CutoffPayoutReconciler(resolved_db, clk)

    app = FastAPI(title="Harbor B4 Payment Clearing Continuous Maintenance Service", version="1.0.0")
    app.state.db_path = resolved_db
    app.state.clock = clk

    def _call(fn, *args, **kwargs) -> Any:
        try:
            return fn(*args, **kwargs)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except NotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {"status": "ok"}

    @app.post("/v1/merchants")
    def api_merchant(req: MerchantReq) -> dict[str, Any]:
        return _call(v1.register_merchant, req.merchant_id, req.name, req.fee_bps, req.is_active)

    @app.post("/v1/fx/quotes")
    def api_fx_quote(req: FxQuoteReq) -> dict[str, Any]:
        return _call(fx.upsert_quote, req.quote_id, req.currency, req.rate_micros)

    @app.get("/v1/fx/quotes/{currency}")
    def api_get_fx(currency: str) -> dict[str, Any]:
        return _call(fx.get_latest_quote, currency)

    @app.post("/v1/splits/rules")
    def api_split_rules(req: SplitRuleReq) -> dict[str, Any]:
        return _call(splitter.set_split_rules, req.merchant_id, [r.model_dump() for r in req.recipients])

    @app.post("/v1/orders/capture")
    def api_capture(req: CaptureReq) -> dict[str, Any]:
        return _call(
            splitter.capture_order,
            req.order_id,
            req.idempotency_key,
            req.merchant_id,
            req.orig_amount_minor,
            req.orig_currency,
            req.fx_quote_id,
        )

    @app.post("/v1/orders/refund")
    def api_refund(req: RefundReq) -> dict[str, Any]:
        return _call(splitter.refund_order, req.refund_id, req.idempotency_key, req.order_id, req.refund_orig_minor)

    @app.get("/v1/orders/{order_id}")
    def api_get_order(order_id: str) -> dict[str, Any]:
        conn = connect_db(resolved_db)
        try:
            row = conn.execute("SELECT * FROM clearing_orders WHERE order_id = ?", (order_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Order not found")
            splits = [
                dict(s)
                for s in conn.execute(
                    "SELECT recipient_id, allocated_cents, clawed_back_cents FROM order_splits WHERE order_id = ? ORDER BY recipient_id",
                    (order_id,),
                ).fetchall()
            ]
            d = dict(row)
            d["splits"] = splits
            return d
        finally:
            conn.close()

    @app.get("/v1/parties/{party_id}/balance")
    def api_party_balance(party_id: str) -> dict[str, Any]:
        return _call(v1.get_party_balance, party_id)

    @app.post("/v1/disputes")
    def api_open_dispute(req: OpenDisputeReq) -> dict[str, Any]:
        return _call(disputes.open_dispute, req.dispute_id, req.order_id, req.dispute_cny_cents, req.dispute_fee_cents)

    @app.post("/v1/disputes/{dispute_id}/evidence")
    def api_dispute_evidence(dispute_id: str, req: EvidenceReq) -> dict[str, Any]:
        return _call(disputes.submit_evidence, dispute_id, req.evidence_ref)

    @app.post("/v1/disputes/{dispute_id}/resolve")
    def api_resolve_dispute(dispute_id: str, req: ResolveDisputeReq) -> dict[str, Any]:
        return _call(disputes.resolve_dispute, dispute_id, req.outcome)

    @app.post("/v1/payouts/run")
    def api_run_payout(req: PayoutBatchReq) -> dict[str, Any]:
        return _call(reconciler.run_payout_batch, req.payout_batch_key, req.party_ids)

    @app.get("/v1/reconcile/audit")
    def api_reconcile_audit() -> dict[str, Any]:
        return _call(reconciler.audit_three_way_conservation)

    return app
