from __future__ import annotations

import contextlib
import pathlib
import sqlite3
import threading
from typing import Iterator


class VirtualClock:
    """Deterministic monotonic millisecond clock."""

    def __init__(self, initial_ms: int = 1_767_300_000_000) -> None:
        self._lock = threading.Lock()
        self._now_ms = int(initial_ms)

    def now_ms(self) -> int:
        with self._lock:
            self._now_ms += 1
            return self._now_ms

    def advance_ms(self, delta_ms: int) -> int:
        if delta_ms < 0:
            raise ValueError("delta_ms must be non-negative")
        with self._lock:
            self._now_ms += int(delta_ms)
            return self._now_ms


def convert_minor_to_cny(orig_minor: int, rate_micros: int) -> int:
    if orig_minor < 0 or rate_micros <= 0:
        raise ValueError("Invalid FX conversion arguments")
    return (int(orig_minor) * int(rate_micros) + 500_000) // 1_000_000


def compute_bps_cents(base_cents: int, bps: int) -> int:
    if base_cents < 0 or bps < 0 or bps > 10000:
        raise ValueError("Invalid bps calculation inputs")
    return (int(base_cents) * int(bps) + 5000) // 10000


def connect_db(db_path: str | pathlib.Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextlib.contextmanager
def immediate_tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def init_db(db_path: str | pathlib.Path) -> None:
    path = pathlib.Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0, isolation_level=None)
    try:
        # Set WAL once during schema initialization
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS merchants (
                merchant_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                fee_bps INTEGER NOT NULL CHECK (fee_bps BETWEEN 0 AND 5000),
                is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                created_ts INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS fx_quotes (
                quote_id TEXT PRIMARY KEY,
                currency TEXT NOT NULL,
                rate_micros INTEGER NOT NULL CHECK (rate_micros > 0),
                effective_ts INTEGER NOT NULL
            );

            INSERT OR IGNORE INTO fx_quotes (quote_id, currency, rate_micros, effective_ts)
            VALUES ('FX_CNY_BASE', 'CNY', 1000000, 1767300000000);

            CREATE TABLE IF NOT EXISTS split_rules (
                merchant_id TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                share_bps INTEGER NOT NULL CHECK (share_bps BETWEEN 1 AND 9999),
                updated_ts INTEGER NOT NULL,
                PRIMARY KEY (merchant_id, recipient_id)
            );

            CREATE TABLE IF NOT EXISTS clearing_orders (
                order_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL UNIQUE,
                merchant_id TEXT NOT NULL,
                orig_currency TEXT NOT NULL DEFAULT 'CNY',
                orig_amount_minor INTEGER NOT NULL CHECK (orig_amount_minor > 0),
                fx_quote_id TEXT NOT NULL DEFAULT 'FX_CNY_BASE',
                locked_rate_micros INTEGER NOT NULL DEFAULT 1000000,
                settlement_cny_cents INTEGER NOT NULL CHECK (settlement_cny_cents > 0),
                platform_fee_cents INTEGER NOT NULL DEFAULT 0,
                refunded_orig_minor INTEGER NOT NULL DEFAULT 0,
                refunded_cny_cents INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'CAPTURED',
                created_ts INTEGER NOT NULL,
                updated_ts INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS order_splits (
                order_id TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                allocated_cents INTEGER NOT NULL,
                clawed_back_cents INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (order_id, recipient_id)
            );

            CREATE TABLE IF NOT EXISTS order_refunds (
                refund_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL UNIQUE,
                order_id TEXT NOT NULL,
                refund_orig_minor INTEGER NOT NULL,
                refund_cny_cents INTEGER NOT NULL,
                fee_refund_cents INTEGER NOT NULL DEFAULT 0,
                created_ts INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chargeback_disputes (
                dispute_id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                merchant_id TEXT NOT NULL,
                dispute_cny_cents INTEGER NOT NULL CHECK (dispute_cny_cents > 0),
                dispute_fee_cents INTEGER NOT NULL DEFAULT 1500,
                status TEXT NOT NULL CHECK (status IN ('OPENED', 'EVIDENCE_SUBMITTED', 'WON', 'LOST')),
                evidence_ref TEXT,
                created_ts INTEGER NOT NULL,
                updated_ts INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ledger_entries (
                entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
                ref_type TEXT NOT NULL,
                ref_id TEXT NOT NULL,
                account_code TEXT NOT NULL,
                party_id TEXT NOT NULL,
                direction TEXT NOT NULL CHECK (direction IN ('DEBIT', 'CREDIT')),
                amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
                created_ts INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settlement_batches (
                payout_batch_key TEXT PRIMARY KEY,
                total_payout_cents INTEGER NOT NULL,
                paid_parties_count INTEGER NOT NULL,
                skipped_nonpositive_count INTEGER NOT NULL,
                details_json TEXT NOT NULL,
                created_ts INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS payout_transfers (
                transfer_id INTEGER PRIMARY KEY AUTOINCREMENT,
                payout_batch_key TEXT NOT NULL,
                party_id TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                created_ts INTEGER NOT NULL
            );
            """
        )
    finally:
        conn.close()
