from __future__ import annotations

import pathlib
from typing import Any

from app.db import VirtualClock, compute_bps_cents, connect_db, immediate_tx


class LegacyV1ClearingService:
    """Stable v1 CNY-only clearing baseline (passes all 12 legacy v1 regression tests)."""

    def __init__(self, db_path: str | pathlib.Path, clock: VirtualClock) -> None:
        self.db_path = pathlib.Path(db_path)
        self.clock = clock

    def register_merchant(self, merchant_id: str, name: str, fee_bps: int, is_active: bool = True) -> dict[str, Any]:
        if not merchant_id.strip() or not name.strip():
            raise ValueError("merchant_id and name required")
        if fee_bps < 0 or fee_bps > 5000:
            raise ValueError("fee_bps must be 0..5000")
        ts = self.clock.now_ms()
        conn = connect_db(self.db_path)
        try:
            with immediate_tx(conn):
                conn.execute(
                    """
                    INSERT INTO merchants (merchant_id, name, fee_bps, is_active, created_ts)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(merchant_id) DO UPDATE SET
                        name = excluded.name,
                        fee_bps = excluded.fee_bps,
                        is_active = excluded.is_active
                    """,
                    (merchant_id, name, int(fee_bps), 1 if is_active else 0, ts),
                )
        finally:
            conn.close()
        return {"merchant_id": merchant_id, "name": name, "fee_bps": int(fee_bps), "is_active": is_active}

    def capture_v1_cny(
        self,
        order_id: str,
        idempotency_key: str,
        merchant_id: str,
        amount_cents: int,
    ) -> dict[str, Any]:
        if not order_id.strip() or not idempotency_key.strip():
            raise ValueError("order_id and idempotency_key required")
        if int(amount_cents) <= 0:
            raise ValueError("amount_cents must be > 0")

        ts = self.clock.now_ms()
        conn = connect_db(self.db_path)
        try:
            with immediate_tx(conn):
                dup = conn.execute(
                    "SELECT * FROM clearing_orders WHERE idempotency_key = ?", (idempotency_key,)
                ).fetchone()
                if dup is not None:
                    d = dict(dup)
                    d["duplicate"] = True
                    return d

                m = conn.execute(
                    "SELECT fee_bps, is_active FROM merchants WHERE merchant_id = ?", (merchant_id,)
                ).fetchone()
                if m is None:
                    raise KeyError(f"Merchant {merchant_id} not found")
                if int(m["is_active"]) != 1:
                    raise PermissionError(f"Merchant {merchant_id} is inactive")

                gross = int(amount_cents)
                fee = compute_bps_cents(gross, int(m["fee_bps"]))
                net = gross - fee

                conn.execute(
                    """
                    INSERT INTO clearing_orders
                        (order_id, idempotency_key, merchant_id, orig_currency, orig_amount_minor,
                         fx_quote_id, locked_rate_micros, settlement_cny_cents, platform_fee_cents,
                         status, created_ts, updated_ts)
                    VALUES (?, ?, ?, 'CNY', ?, 'FX_CNY_BASE', 1000000, ?, ?, 'CAPTURED', ?, ?)
                    """,
                    (order_id, idempotency_key, merchant_id, gross, gross, fee, ts, ts),
                )
                conn.execute(
                    "INSERT INTO order_splits (order_id, recipient_id, allocated_cents, clawed_back_cents) VALUES (?, ?, ?, 0)",
                    (order_id, merchant_id, net),
                )
                postings = [
                    ("CAPTURE", order_id, "CHANNEL_RECEIVABLE", "CHANNEL", "DEBIT", gross, ts),
                    ("CAPTURE", order_id, "PARTY_PAYABLE", merchant_id, "CREDIT", net, ts),
                ]
                if fee > 0:
                    postings.append(("CAPTURE", order_id, "PLATFORM_FEE_REVENUE", "PLATFORM", "CREDIT", fee, ts))
                conn.executemany(
                    """
                    INSERT INTO ledger_entries
                        (ref_type, ref_id, account_code, party_id, direction, amount_cents, created_ts)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    postings,
                )
                return {
                    "order_id": order_id,
                    "merchant_id": merchant_id,
                    "orig_currency": "CNY",
                    "orig_amount_minor": gross,
                    "settlement_cny_cents": gross,
                    "platform_fee_cents": fee,
                    "net_merchant_cents": net,
                    "duplicate": False,
                }
        finally:
            conn.close()

    def refund_v1_full(self, refund_id: str, idempotency_key: str, order_id: str) -> dict[str, Any]:
        ts = self.clock.now_ms()
        conn = connect_db(self.db_path)
        try:
            with immediate_tx(conn):
                dup = conn.execute("SELECT * FROM order_refunds WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
                if dup is not None:
                    d = dict(dup)
                    d["duplicate"] = True
                    return d
                order = conn.execute("SELECT * FROM clearing_orders WHERE order_id = ?", (order_id,)).fetchone()
                if order is None:
                    raise KeyError(f"Order {order_id} not found")
                if int(order["refunded_orig_minor"]) > 0:
                    raise RuntimeError("Order already refunded")

                gross = int(order["settlement_cny_cents"])
                fee = int(order["platform_fee_cents"])
                net = gross - fee
                mid = str(order["merchant_id"])

                conn.execute(
                    """
                    INSERT INTO order_refunds
                        (refund_id, idempotency_key, order_id, refund_orig_minor, refund_cny_cents, fee_refund_cents, created_ts)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (refund_id, idempotency_key, order_id, int(order["orig_amount_minor"]), gross, fee, ts),
                )
                conn.execute(
                    "UPDATE clearing_orders SET refunded_orig_minor = orig_amount_minor, refunded_cny_cents = settlement_cny_cents, status = 'REFUNDED', updated_ts = ? WHERE order_id = ?",
                    (ts, order_id),
                )
                conn.execute(
                    "UPDATE order_splits SET clawed_back_cents = allocated_cents WHERE order_id = ?",
                    (order_id,),
                )
                postings = [
                    ("REFUND", refund_id, "PARTY_PAYABLE", mid, "DEBIT", net, ts),
                    ("REFUND", refund_id, "CHANNEL_RECEIVABLE", "CHANNEL", "CREDIT", gross, ts),
                ]
                if fee > 0:
                    postings.append(("REFUND", refund_id, "PLATFORM_FEE_REVENUE", "PLATFORM", "DEBIT", fee, ts))
                conn.executemany(
                    """
                    INSERT INTO ledger_entries
                        (ref_type, ref_id, account_code, party_id, direction, amount_cents, created_ts)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    postings,
                )
                return {
                    "refund_id": refund_id,
                    "order_id": order_id,
                    "refund_cny_cents": gross,
                    "fee_refund_cents": fee,
                    "duplicate": False,
                }
        finally:
            conn.close()

    def get_party_balance(self, party_id: str) -> dict[str, Any]:
        conn = connect_db(self.db_path)
        try:
            cr = int(
                conn.execute(
                    "SELECT COALESCE(SUM(amount_cents), 0) FROM ledger_entries WHERE account_code = 'PARTY_PAYABLE' AND party_id = ? AND direction = 'CREDIT'",
                    (party_id,),
                ).fetchone()[0]
            )
            db = int(
                conn.execute(
                    "SELECT COALESCE(SUM(amount_cents), 0) FROM ledger_entries WHERE account_code = 'PARTY_PAYABLE' AND party_id = ? AND direction = 'DEBIT'",
                    (party_id,),
                ).fetchone()[0]
            )
            frozen = int(
                conn.execute(
                    "SELECT COALESCE(SUM(dispute_cny_cents), 0) FROM chargeback_disputes WHERE merchant_id = ? AND status IN ('OPENED', 'EVIDENCE_SUBMITTED')",
                    (party_id,),
                ).fetchone()[0]
            )
            paid = int(
                conn.execute(
                    "SELECT COALESCE(SUM(amount_cents), 0) FROM payout_transfers WHERE party_id = ?",
                    (party_id,),
                ).fetchone()[0]
            )
            net_ledger = cr - db
            return {
                "party_id": party_id,
                "ledger_net_cents": net_ledger,
                "frozen_cents": frozen,
                "already_paid_cents": paid,
                "available_payout_cents": net_ledger - frozen - paid,
            }
        finally:
            conn.close()
