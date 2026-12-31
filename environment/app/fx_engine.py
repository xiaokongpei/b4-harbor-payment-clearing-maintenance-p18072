from __future__ import annotations

import pathlib
from typing import Any

from app.db import VirtualClock


class MultiCurrencyFxEngine:
    """Baseline stub: multi-currency FX quotes and locked-rate conversion not implemented in v1."""

    def __init__(self, db_path: str | pathlib.Path, clock: VirtualClock) -> None:
        self.db_path = pathlib.Path(db_path)
        self.clock = clock

    def upsert_quote(self, quote_id: str, currency: str, rate_micros: int) -> dict[str, Any]:
        raise NotImplementedError("R1 Multi-currency FX quote registry not implemented in baseline")

    def get_latest_quote(self, currency: str) -> dict[str, Any]:
        if currency == "CNY":
            return {"quote_id": "FX_CNY_BASE", "currency": "CNY", "rate_micros": 1_000_000}
        raise NotImplementedError("R1 Multi-currency FX lookup not implemented in baseline")
