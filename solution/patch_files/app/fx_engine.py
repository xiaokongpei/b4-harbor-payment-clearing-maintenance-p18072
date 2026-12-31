from __future__ import annotations

import pathlib
from typing import Any

from app.db import VirtualClock, connect_db, immediate_tx


class MultiCurrencyFxEngine:
    """M1/R1 Multi-currency FX quote registry & deterministic locked-rate lookup."""

    def __init__(self, db_path: str | pathlib.Path, clock: VirtualClock) -> None:
        self.db_path = pathlib.Path(db_path)
        self.clock = clock

    def upsert_quote(self, quote_id: str, currency: str, rate_micros: int) -> dict[str, Any]:
        cur = currency.strip().upper()
        qid = quote_id.strip()
        if not qid or len(cur) != 3 or int(rate_micros) <= 0:
            raise ValueError("Valid quote_id, 3-letter currency, and positive rate_micros required")
        if cur == "CNY" and int(rate_micros) != 1_000_000:
            raise ValueError("CNY settlement base currency rate_micros must equal 1000000")
        ts = self.clock.now_ms()
        conn = connect_db(self.db_path)
        try:
            with immediate_tx(conn):
                conn.execute(
                    """
                    INSERT INTO fx_quotes (quote_id, currency, rate_micros, effective_ts)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(quote_id) DO UPDATE SET
                        currency = excluded.currency,
                        rate_micros = excluded.rate_micros,
                        effective_ts = excluded.effective_ts
                    """,
                    (qid, cur, int(rate_micros), ts),
                )
        finally:
            conn.close()
        return {"quote_id": qid, "currency": cur, "rate_micros": int(rate_micros), "effective_ts": ts}

    def get_latest_quote(self, currency: str) -> dict[str, Any]:
        cur = currency.strip().upper()
        conn = connect_db(self.db_path)
        try:
            row = conn.execute(
                "SELECT quote_id, currency, rate_micros, effective_ts FROM fx_quotes WHERE currency = ? ORDER BY effective_ts DESC, rowid DESC LIMIT 1",
                (cur,),
            ).fetchone()
            if row is None:
                raise KeyError(f"FX quote for currency {cur} not found")
            return dict(row)
        finally:
            conn.close()
