from __future__ import annotations

import pathlib
from typing import Any

from app.db import VirtualClock, connect_db, immediate_tx


class ChargebackDisputeManager:
    """M3/R3 Chargeback dispute reserve freeze, evidence transition, and WON/LOST ledger resolution."""

    def __init__(self, db_path: str | pathlib.Path, clock: VirtualClock) -> None:
        self.db_path = pathlib.Path(db_path)
        self.clock = clock

    def open_dispute(
        self,
        dispute_id: str,
        order_id: str,
        dispute_cny_cents: int,
        dispute_fee_cents: int = 1500,
    ) -> dict[str, Any]:
        if not dispute_id.strip() or int(dispute_cny_cents) <= 0 or int(dispute_fee_cents) < 0:
            raise ValueError("Invalid dispute inputs")

        ts = self.clock.now_ms()
        conn = connect_db(self.db_path)
        try:
            with immediate_tx(conn):
                order = conn.execute("SELECT * FROM clearing_orders WHERE order_id = ?", (order_id,)).fetchone()
                if order is None:
                    raise KeyError(f"Order {order_id} not found")

                existing_active = conn.execute(
                    "SELECT dispute_id FROM chargeback_disputes WHERE order_id = ? AND status IN ('OPENED', 'EVIDENCE_SUBMITTED', 'LOST')",
                    (order_id,),
                ).fetchone()
                if existing_active is not None:
                    raise RuntimeError(f"Order {order_id} already has active or lost dispute {existing_active['dispute_id']}")

                unrefunded_cny = int(order["settlement_cny_cents"]) - int(order["refunded_cny_cents"])
                if int(dispute_cny_cents) > unrefunded_cny:
                    raise RuntimeError(
                        f"Dispute amount {dispute_cny_cents} exceeds remaining unrefunded settlement {unrefunded_cny}"
                    )

                mid = str(order["merchant_id"])
                conn.execute(
                    """
                    INSERT INTO chargeback_disputes
                        (dispute_id, order_id, merchant_id, dispute_cny_cents, dispute_fee_cents, status, created_ts, updated_ts)
                    VALUES (?, ?, ?, ?, ?, 'OPENED', ?, ?)
                    """,
                    (dispute_id, order_id, mid, int(dispute_cny_cents), int(dispute_fee_cents), ts, ts),
                )
        finally:
            conn.close()
        return {
            "dispute_id": dispute_id,
            "order_id": order_id,
            "merchant_id": mid,
            "dispute_cny_cents": int(dispute_cny_cents),
            "dispute_fee_cents": int(dispute_fee_cents),
            "status": "OPENED",
        }

    def submit_evidence(self, dispute_id: str, evidence_ref: str) -> dict[str, Any]:
        if not evidence_ref.strip():
            raise ValueError("evidence_ref cannot be empty")
        ts = self.clock.now_ms()
        conn = connect_db(self.db_path)
        try:
            with immediate_tx(conn):
                row = conn.execute(
                    "SELECT * FROM chargeback_disputes WHERE dispute_id = ?", (dispute_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(f"Dispute {dispute_id} not found")
                if str(row["status"]) != "OPENED":
                    raise RuntimeError(f"Cannot submit evidence in status {row['status']}")
                conn.execute(
                    "UPDATE chargeback_disputes SET status = 'EVIDENCE_SUBMITTED', evidence_ref = ?, updated_ts = ? WHERE dispute_id = ?",
                    (evidence_ref, ts, dispute_id),
                )
        finally:
            conn.close()
        return {"dispute_id": dispute_id, "status": "EVIDENCE_SUBMITTED", "evidence_ref": evidence_ref}

    def resolve_dispute(self, dispute_id: str, outcome: str) -> dict[str, Any]:
        out = outcome.strip().upper()
        if out not in ("WON", "LOST"):
            raise ValueError("outcome must be WON or LOST")
        ts = self.clock.now_ms()
        conn = connect_db(self.db_path)
        try:
            with immediate_tx(conn):
                row = conn.execute(
                    "SELECT * FROM chargeback_disputes WHERE dispute_id = ?", (dispute_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(f"Dispute {dispute_id} not found")
                if str(row["status"]) not in ("OPENED", "EVIDENCE_SUBMITTED"):
                    raise RuntimeError(f"Dispute {dispute_id} is already finalized as {row['status']}")

                conn.execute(
                    "UPDATE chargeback_disputes SET status = ?, updated_ts = ? WHERE dispute_id = ?",
                    (out, ts, dispute_id),
                )

                mid = str(row["merchant_id"])
                amt = int(row["dispute_cny_cents"])
                dfee = int(row["dispute_fee_cents"])

                if out == "LOST":
                    # Permanent debit of dispute principal + dispute fee with balanced double-entry postings
                    postings = [
                        ("DISPUTE_LOST", dispute_id, "PARTY_PAYABLE", mid, "DEBIT", amt, ts),
                        ("DISPUTE_LOST", dispute_id, "CHANNEL_RECEIVABLE", "CHANNEL", "CREDIT", amt, ts),
                    ]
                    if dfee > 0:
                        postings.append(("DISPUTE_FEE", dispute_id, "PARTY_PAYABLE", mid, "DEBIT", dfee, ts))
                        postings.append(("DISPUTE_FEE", dispute_id, "DISPUTE_FEE_REVENUE", "PLATFORM", "CREDIT", dfee, ts))
                    conn.executemany(
                        """
                        INSERT INTO ledger_entries
                            (ref_type, ref_id, account_code, party_id, direction, amount_cents, created_ts)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        postings,
                    )
                    conn.execute(
                        "UPDATE clearing_orders SET status = 'CHARGEBACK_LOST', updated_ts = ? WHERE order_id = ?",
                        (ts, str(row["order_id"])),
                    )
        finally:
            conn.close()
        return {
            "dispute_id": dispute_id,
            "order_id": str(row["order_id"]),
            "merchant_id": mid,
            "status": out,
            "debited_cents": (amt + dfee) if out == "LOST" else 0,
        }
