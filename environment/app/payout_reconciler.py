from __future__ import annotations

import pathlib
from typing import Any

from app.db import VirtualClock


class CutoffPayoutReconciler:
    """Baseline stub: R4 T+1 cutoff payout with dispute freeze isolation & 3-way reconciliation not implemented."""

    def __init__(self, db_path: str | pathlib.Path, clock: VirtualClock) -> None:
        self.db_path = pathlib.Path(db_path)
        self.clock = clock

    def run_payout_batch(self, payout_batch_key: str, party_ids: list[str] | None = None) -> dict[str, Any]:
        raise NotImplementedError("R4 T+1 payout batching not implemented in baseline")

    def audit_three_way_conservation(self) -> dict[str, Any]:
        raise NotImplementedError("R4 3-way integer-cent conservation audit not implemented in baseline")
