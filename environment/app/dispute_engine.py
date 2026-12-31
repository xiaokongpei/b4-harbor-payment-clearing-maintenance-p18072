from __future__ import annotations

import pathlib
from typing import Any

from app.db import VirtualClock


class ChargebackDisputeManager:
    """Baseline stub: R3 chargeback dispute reserve freeze and resolution lifecycle not implemented."""

    def __init__(self, db_path: str | pathlib.Path, clock: VirtualClock) -> None:
        self.db_path = pathlib.Path(db_path)
        self.clock = clock

    def open_dispute(self, dispute_id: str, order_id: str, dispute_cny_cents: int, dispute_fee_cents: int = 1500) -> dict[str, Any]:
        raise NotImplementedError("R3 Chargeback dispute freeze not implemented in baseline")

    def submit_evidence(self, dispute_id: str, evidence_ref: str) -> dict[str, Any]:
        raise NotImplementedError("R3 Chargeback evidence submission not implemented in baseline")

    def resolve_dispute(self, dispute_id: str, outcome: str) -> dict[str, Any]:
        raise NotImplementedError("R3 Chargeback resolution not implemented in baseline")
