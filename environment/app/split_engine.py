from __future__ import annotations

import pathlib
from typing import Any

from app.db import VirtualClock
from app.legacy_v1 import LegacyV1ClearingService


class HierarchicalSplitEngine:
    """Baseline stub: only supports legacy v1 CNY capture & full refund; lacks R1 FX + R2 splits + partial refund clawback."""

    def __init__(self, db_path: str | pathlib.Path, clock: VirtualClock) -> None:
        self.db_path = pathlib.Path(db_path)
        self.clock = clock
        self.v1 = LegacyV1ClearingService(self.db_path, self.clock)

    def set_split_rules(self, merchant_id: str, recipients: list[dict[str, Any]]) -> dict[str, Any]:
        raise NotImplementedError("R2 Multi-party split rules not implemented in baseline")

    def capture_order(
        self,
        order_id: str,
        idempotency_key: str,
        merchant_id: str,
        orig_amount_minor: int,
        orig_currency: str = "CNY",
        fx_quote_id: str | None = None,
    ) -> dict[str, Any]:
        if orig_currency != "CNY" or fx_quote_id is not None:
            raise NotImplementedError("R1/R2 Multi-currency FX & split capture not implemented in baseline")
        return self.v1.capture_v1_cny(order_id, idempotency_key, merchant_id, orig_amount_minor)

    def refund_order(
        self,
        refund_id: str,
        idempotency_key: str,
        order_id: str,
        refund_orig_minor: int | None = None,
    ) -> dict[str, Any]:
        if refund_orig_minor is not None:
            raise NotImplementedError("R1/R2 Partial refund & proportional split clawback not implemented in baseline")
        return self.v1.refund_v1_full(refund_id, idempotency_key, order_id)
