from __future__ import annotations

import json
import pathlib
from typing import Any

from app.db import VirtualClock, connect_db, immediate_tx


class CutoffPayoutReconciler:
    """M4/R4 Idempotent T+1 payout batcher with dispute-freeze isolation, negative-balance carryover, & 3-way audit."""

    def __init__(self, db_path: str | pathlib.Path, clock: VirtualClock) -> None:
        self.db_path = pathlib.Path(db_path)
        self.clock = clock

    def run_payout_batch(self, payout_batch_key: str, party_ids: list[str] | None = None) -> dict[str, Any]:
        bkey = payout_batch_key.strip()
        if not bkey:
            raise ValueError("payout_batch_key required")
        ts = self.clock.now_ms()
        conn = connect_db(self.db_path)
        try:
            with immediate_tx(conn):
                dup = conn.execute(
                    "SELECT * FROM settlement_batches WHERE payout_batch_key = ?", (bkey,)
                ).fetchone()
                if dup is not None:
                    return {
                        "payout_batch_key": bkey,
                        "total_payout_cents": int(dup["total_payout_cents"]),
                        "paid_parties_count": int(dup["paid_parties_count"]),
                        "skipped_nonpositive_count": int(dup["skipped_nonpositive_count"]),
                        "transfers": json.loads(str(dup["details_json"])),
                        "duplicate": True,
                    }

                if party_ids:
                    targets = sorted({str(p).strip() for p in party_ids if str(p).strip()})
                else:
                    rows = conn.execute(
                        "SELECT DISTINCT party_id FROM ledger_entries WHERE account_code = 'PARTY_PAYABLE' ORDER BY party_id ASC"
                    ).fetchall()
                    targets = [str(r["party_id"]) for r in rows]

                transfers: list[dict[str, Any]] = []
                skipped_nonpositive = 0
                total_paid = 0

                for pid in targets:
                    cr = int(
                        conn.execute(
                            "SELECT COALESCE(SUM(amount_cents), 0) FROM ledger_entries WHERE account_code = 'PARTY_PAYABLE' AND party_id = ? AND direction = 'CREDIT'",
                            (pid,),
                        ).fetchone()[0]
                    )
                    db = int(
                        conn.execute(
                            "SELECT COALESCE(SUM(amount_cents), 0) FROM ledger_entries WHERE account_code = 'PARTY_PAYABLE' AND party_id = ? AND direction = 'DEBIT'",
                            (pid,),
                        ).fetchone()[0]
                    )
                    frozen = int(
                        conn.execute(
                            "SELECT COALESCE(SUM(dispute_cny_cents), 0) FROM chargeback_disputes WHERE merchant_id = ? AND status IN ('OPENED', 'EVIDENCE_SUBMITTED')",
                            (pid,),
                        ).fetchone()[0]
                    )
                    already_paid = int(
                        conn.execute(
                            "SELECT COALESCE(SUM(amount_cents), 0) FROM payout_transfers WHERE party_id = ?",
                            (pid,),
                        ).fetchone()[0]
                    )
                    avail = (cr - db) - frozen - already_paid
                    if avail <= 0:
                        skipped_nonpositive += 1
                        continue

                    conn.execute(
                        "INSERT INTO payout_transfers (payout_batch_key, party_id, amount_cents, created_ts) VALUES (?, ?, ?, ?)",
                        (bkey, pid, avail, ts),
                    )
                    transfers.append({"party_id": pid, "amount_cents": avail})
                    total_paid += avail

                conn.execute(
                    """
                    INSERT INTO settlement_batches
                        (payout_batch_key, total_payout_cents, paid_parties_count, skipped_nonpositive_count, details_json, created_ts)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (bkey, total_paid, len(transfers), skipped_nonpositive, json.dumps(transfers), ts),
                )

                return {
                    "payout_batch_key": bkey,
                    "total_payout_cents": total_paid,
                    "paid_parties_count": len(transfers),
                    "skipped_nonpositive_count": skipped_nonpositive,
                    "transfers": transfers,
                    "duplicate": False,
                }
        finally:
            conn.close()

    def audit_three_way_conservation(self) -> dict[str, Any]:
        conn = connect_db(self.db_path)
        try:
            total_debit = int(
                conn.execute("SELECT COALESCE(SUM(amount_cents), 0) FROM ledger_entries WHERE direction = 'DEBIT'").fetchone()[0]
            )
            total_credit = int(
                conn.execute("SELECT COALESCE(SUM(amount_cents), 0) FROM ledger_entries WHERE direction = 'CREDIT'").fetchone()[0]
            )
            double_entry_diff = abs(total_debit - total_credit)

            # Check order-level split + fee conservation == settlement_cny_cents
            orders = conn.execute(
                "SELECT order_id, settlement_cny_cents, platform_fee_cents, refunded_cny_cents FROM clearing_orders"
            ).fetchall()
            order_split_drift = 0
            over_clawback_count = 0
            for o in orders:
                oid = str(o["order_id"])
                s_row = conn.execute(
                    "SELECT COALESCE(SUM(allocated_cents), 0) AS alloc, COALESCE(SUM(clawed_back_cents), 0) AS cb FROM order_splits WHERE order_id = ?",
                    (oid,),
                ).fetchone()
                expected_alloc = int(o["settlement_cny_cents"]) - int(o["platform_fee_cents"])
                order_split_drift += abs(expected_alloc - int(s_row["alloc"]))

                bad_cb = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM order_splits WHERE order_id = ? AND clawed_back_cents > allocated_cents",
                        (oid,),
                    ).fetchone()[0]
                )
                over_clawback_count += bad_cb

            # Check global party net parity: (splits alloc - splits cb - lost_disputes) == (ledger PARTY_PAYABLE credit - debit)
            split_net = int(
                conn.execute("SELECT COALESCE(SUM(allocated_cents - clawed_back_cents), 0) FROM order_splits").fetchone()[0]
            )
            lost_disp_total = int(
                conn.execute(
                    "SELECT COALESCE(SUM(dispute_cny_cents + dispute_fee_cents), 0) FROM chargeback_disputes WHERE status = 'LOST'"
                ).fetchone()[0]
            )
            ledger_party_net = int(
                conn.execute(
                    """
                    SELECT COALESCE(SUM(CASE WHEN direction='CREDIT' THEN amount_cents ELSE -amount_cents END), 0)
                    FROM ledger_entries
                    WHERE account_code = 'PARTY_PAYABLE'
                    """
                ).fetchone()[0]
            )
            party_parity_diff = abs((split_net - lost_disp_total) - ledger_party_net)

            # Check no negative payout transfers
            neg_payouts = int(
                conn.execute("SELECT COUNT(*) FROM payout_transfers WHERE amount_cents <= 0").fetchone()[0]
            )

            drift_cents = double_entry_diff + order_split_drift + party_parity_diff
            conserved = (drift_cents == 0 and over_clawback_count == 0 and neg_payouts == 0)
            return {
                "conserved": conserved,
                "total_debit_cents": total_debit,
                "total_credit_cents": total_credit,
                "double_entry_diff": double_entry_diff,
                "order_split_drift": order_split_drift,
                "party_parity_diff": party_parity_diff,
                "over_clawback_count": over_clawback_count,
                "drift_cents": drift_cents,
            }
        finally:
            conn.close()
