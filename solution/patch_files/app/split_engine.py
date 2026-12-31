from __future__ import annotations

import pathlib
from typing import Any

from app.db import VirtualClock, compute_bps_cents, connect_db, convert_minor_to_cny, immediate_tx


class HierarchicalSplitEngine:
    """M2/R2 Multi-currency FX-locked capture, multi-party split allocation, and proportional partial-refund clawback."""

    def __init__(self, db_path: str | pathlib.Path, clock: VirtualClock) -> None:
        self.db_path = pathlib.Path(db_path)
        self.clock = clock

    def set_split_rules(self, merchant_id: str, recipients: list[dict[str, Any]]) -> dict[str, Any]:
        ts = self.clock.now_ms()
        conn = connect_db(self.db_path)
        try:
            with immediate_tx(conn):
                m = conn.execute(
                    "SELECT fee_bps FROM merchants WHERE merchant_id = ?", (merchant_id,)
                ).fetchone()
                if m is None:
                    raise KeyError(f"Merchant {merchant_id} not found")
                fee_bps = int(m["fee_bps"])
                seen: set[str] = set()
                total_sub_bps = 0
                cleaned: list[tuple[str, int]] = []
                for r in recipients:
                    rid = str(r["recipient_id"]).strip()
                    bps = int(r["share_bps"])
                    if not rid or rid == merchant_id:
                        raise ValueError("Split recipient_id must be non-empty and distinct from primary merchant")
                    if rid in seen:
                        raise ValueError(f"Duplicate split recipient: {rid}")
                    if bps <= 0 or bps >= 10000:
                        raise ValueError("share_bps must be in 1..9999")
                    seen.add(rid)
                    total_sub_bps += bps
                    cleaned.append((rid, bps))

                if fee_bps + total_sub_bps > 10000:
                    raise ValueError(f"platform fee_bps ({fee_bps}) + split bps ({total_sub_bps}) exceeds 10000")

                conn.execute("DELETE FROM split_rules WHERE merchant_id = ?", (merchant_id,))
                for rid, bps in cleaned:
                    conn.execute(
                        "INSERT INTO split_rules (merchant_id, recipient_id, share_bps, updated_ts) VALUES (?, ?, ?, ?)",
                        (merchant_id, rid, bps, ts),
                    )
        finally:
            conn.close()
        return {
            "merchant_id": merchant_id,
            "platform_fee_bps": fee_bps,
            "sub_recipients_bps": total_sub_bps,
            "primary_remainder_bps": 10000 - fee_bps - total_sub_bps,
            "recipients": [{"recipient_id": rid, "share_bps": bps} for rid, bps in cleaned],
        }

    def capture_order(
        self,
        order_id: str,
        idempotency_key: str,
        merchant_id: str,
        orig_amount_minor: int,
        orig_currency: str = "CNY",
        fx_quote_id: str | None = None,
    ) -> dict[str, Any]:
        cur_code = orig_currency.strip().upper()
        if not order_id.strip() or not idempotency_key.strip() or int(orig_amount_minor) <= 0:
            raise ValueError("Invalid capture order inputs")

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

                # Resolve & lock FX quote snapshot
                if fx_quote_id:
                    q = conn.execute(
                        "SELECT quote_id, currency, rate_micros FROM fx_quotes WHERE quote_id = ?",
                        (fx_quote_id,),
                    ).fetchone()
                    if q is None or str(q["currency"]) != cur_code:
                        raise KeyError(f"FX quote {fx_quote_id} for {cur_code} not found")
                else:
                    q = conn.execute(
                        "SELECT quote_id, currency, rate_micros FROM fx_quotes WHERE currency = ? ORDER BY effective_ts DESC, rowid DESC LIMIT 1",
                        (cur_code,),
                    ).fetchone()
                    if q is None:
                        raise KeyError(f"No FX quote available for currency {cur_code}")

                locked_qid = str(q["quote_id"])
                locked_rate = int(q["rate_micros"])
                settlement_cny = convert_minor_to_cny(int(orig_amount_minor), locked_rate)
                if settlement_cny <= 0:
                    raise ValueError("Converted settlement amount must be > 0 cents")

                fee_bps = int(m["fee_bps"])
                platform_fee = compute_bps_cents(settlement_cny, fee_bps)
                distributable = settlement_cny - platform_fee

                # Compute exact integer-cent splits with primary merchant absorbing exact remainder (0 cent drift!)
                rules = conn.execute(
                    "SELECT recipient_id, share_bps FROM split_rules WHERE merchant_id = ? ORDER BY recipient_id ASC",
                    (merchant_id,),
                ).fetchall()

                allocs: list[tuple[str, int]] = []
                sub_sum = 0
                for r in rules:
                    share_amt = compute_bps_cents(settlement_cny, int(r["share_bps"]))
                    share_amt = min(share_amt, distributable - sub_sum)
                    if share_amt > 0:
                        allocs.append((str(r["recipient_id"]), share_amt))
                        sub_sum += share_amt

                primary_amt = distributable - sub_sum
                allocs.insert(0, (merchant_id, primary_amt))

                conn.execute(
                    """
                    INSERT INTO clearing_orders
                        (order_id, idempotency_key, merchant_id, orig_currency, orig_amount_minor,
                         fx_quote_id, locked_rate_micros, settlement_cny_cents, platform_fee_cents,
                         refunded_orig_minor, refunded_cny_cents, status, created_ts, updated_ts)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 'CAPTURED', ?, ?)
                    """,
                    (
                        order_id,
                        idempotency_key,
                        merchant_id,
                        cur_code,
                        int(orig_amount_minor),
                        locked_qid,
                        locked_rate,
                        settlement_cny,
                        platform_fee,
                        ts,
                        ts,
                    ),
                )

                for rid, amt in allocs:
                    conn.execute(
                        "INSERT INTO order_splits (order_id, recipient_id, allocated_cents, clawed_back_cents) VALUES (?, ?, ?, 0)",
                        (order_id, rid, amt),
                    )

                postings = [("CAPTURE", order_id, "CHANNEL_RECEIVABLE", "CHANNEL", "DEBIT", settlement_cny, ts)]
                for rid, amt in allocs:
                    if amt > 0:
                        postings.append(("CAPTURE", order_id, "PARTY_PAYABLE", rid, "CREDIT", amt, ts))
                if platform_fee > 0:
                    postings.append(("CAPTURE", order_id, "PLATFORM_FEE_REVENUE", "PLATFORM", "CREDIT", platform_fee, ts))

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
                    "orig_currency": cur_code,
                    "orig_amount_minor": int(orig_amount_minor),
                    "fx_quote_id": locked_qid,
                    "locked_rate_micros": locked_rate,
                    "settlement_cny_cents": settlement_cny,
                    "platform_fee_cents": platform_fee,
                    "splits": [{"recipient_id": rid, "allocated_cents": amt} for rid, amt in allocs],
                    "duplicate": False,
                }
        finally:
            conn.close()

    def refund_order(
        self,
        refund_id: str,
        idempotency_key: str,
        order_id: str,
        refund_orig_minor: int | None = None,
    ) -> dict[str, Any]:
        ts = self.clock.now_ms()
        conn = connect_db(self.db_path)
        try:
            with immediate_tx(conn):
                dup = conn.execute(
                    "SELECT * FROM order_refunds WHERE idempotency_key = ?", (idempotency_key,)
                ).fetchone()
                if dup is not None:
                    d = dict(dup)
                    d["duplicate"] = True
                    return d

                order = conn.execute(
                    "SELECT * FROM clearing_orders WHERE order_id = ?", (order_id,)
                ).fetchone()
                if order is None:
                    raise KeyError(f"Order {order_id} not found")

                # R3 coupling: block refund if a LOST dispute already closed the order or active dispute covers remaining balance
                lost_disp = conn.execute(
                    "SELECT 1 FROM chargeback_disputes WHERE order_id = ? AND status = 'LOST'",
                    (order_id,),
                ).fetchone()
                if lost_disp is not None:
                    raise RuntimeError(f"Order {order_id} has a LOST chargeback dispute and cannot be refunded")

                orig_total = int(order["orig_amount_minor"])
                prev_ref_orig = int(order["refunded_orig_minor"])
                rem_orig = orig_total - prev_ref_orig
                if rem_orig <= 0:
                    raise RuntimeError(f"Order {order_id} is already fully refunded")

                req_orig = rem_orig if refund_orig_minor is None else int(refund_orig_minor)
                if req_orig <= 0 or req_orig > rem_orig:
                    raise RuntimeError(f"Refund amount {req_orig} exceeds remaining refundable {rem_orig}")

                # R1 invariant: compute cumulative refunded CNY strictly using the order's LOCKED FX rate!
                locked_rate = int(order["locked_rate_micros"])
                new_cum_orig = prev_ref_orig + req_orig
                settlement_total = int(order["settlement_cny_cents"])
                prev_ref_cny = int(order["refunded_cny_cents"])

                if new_cum_orig == orig_total:
                    new_cum_cny = settlement_total
                else:
                    new_cum_cny = min(settlement_total, convert_minor_to_cny(new_cum_orig, locked_rate))
                refund_cny = new_cum_cny - prev_ref_cny

                # Check open dispute reserve headroom
                active_disp = int(
                    conn.execute(
                        "SELECT COALESCE(SUM(dispute_cny_cents), 0) FROM chargeback_disputes WHERE order_id = ? AND status IN ('OPENED', 'EVIDENCE_SUBMITTED')",
                        (order_id,),
                    ).fetchone()[0]
                )
                if settlement_total - new_cum_cny < active_disp:
                    raise RuntimeError("Refund violates active chargeback dispute reserve headroom")

                # Proportional fee refund using cumulative rounding so final partial refund clears exact fee!
                total_fee = int(order["platform_fee_cents"])
                prev_fee_ref = int(
                    conn.execute(
                        "SELECT COALESCE(SUM(fee_refund_cents), 0) FROM order_refunds WHERE order_id = ?",
                        (order_id,),
                    ).fetchone()[0]
                )
                if new_cum_cny == settlement_total:
                    fee_refund = total_fee - prev_fee_ref
                else:
                    target_cum_fee = (total_fee * new_cum_cny + settlement_total // 2) // settlement_total
                    fee_refund = max(0, min(total_fee - prev_fee_ref, target_cum_fee - prev_fee_ref))

                party_refund_budget = refund_cny - fee_refund

                # R2 proportional clawback across all split recipients (exact cent conservation, zero over-clawback!)
                splits = conn.execute(
                    "SELECT recipient_id, allocated_cents, clawed_back_cents FROM order_splits WHERE order_id = ? ORDER BY recipient_id ASC",
                    (order_id,),
                ).fetchall()
                primary_mid = str(order["merchant_id"])
                non_primary = [s for s in splits if str(s["recipient_id"]) != primary_mid]
                primary_row = next(s for s in splits if str(s["recipient_id"]) == primary_mid)

                clawbacks: list[tuple[str, int]] = []
                clawed_non_primary_sum = 0
                for s in non_primary:
                    alloc = int(s["allocated_cents"])
                    prev_cb = int(s["clawed_back_cents"])
                    rem_alloc = alloc - prev_cb
                    if new_cum_cny == settlement_total:
                        cb = rem_alloc
                    else:
                        target_cum_cb = (alloc * new_cum_cny + settlement_total // 2) // settlement_total
                        cb = max(0, min(rem_alloc, target_cum_cb - prev_cb))
                    cb = min(cb, party_refund_budget - clawed_non_primary_sum)
                    clawbacks.append((str(s["recipient_id"]), cb))
                    clawed_non_primary_sum += cb

                primary_rem = int(primary_row["allocated_cents"]) - int(primary_row["clawed_back_cents"])
                primary_cb = party_refund_budget - clawed_non_primary_sum
                if primary_cb > primary_rem:
                    # Rebalance overflow onto remaining non-primary recipients if rounding pushed 1 cent
                    overflow = primary_cb - primary_rem
                    primary_cb = primary_rem
                    for idx, (rid, cb) in enumerate(clawbacks):
                        s_row = non_primary[idx]
                        headroom = (int(s_row["allocated_cents"]) - int(s_row["clawed_back_cents"])) - cb
                        take = min(overflow, headroom)
                        if take > 0:
                            clawbacks[idx] = (rid, cb + take)
                            overflow -= take
                clawbacks.insert(0, (primary_mid, primary_cb))

                for rid, cb in clawbacks:
                    if cb > 0:
                        conn.execute(
                            "UPDATE order_splits SET clawed_back_cents = clawed_back_cents + ? WHERE order_id = ? AND recipient_id = ?",
                            (cb, order_id, rid),
                        )

                new_status = "REFUNDED" if new_cum_orig == orig_total else "PARTIALLY_REFUNDED"
                conn.execute(
                    """
                    UPDATE clearing_orders
                    SET refunded_orig_minor = ?, refunded_cny_cents = ?, status = ?, updated_ts = ?
                    WHERE order_id = ?
                    """,
                    (new_cum_orig, new_cum_cny, new_status, ts, order_id),
                )
                conn.execute(
                    """
                    INSERT INTO order_refunds
                        (refund_id, idempotency_key, order_id, refund_orig_minor, refund_cny_cents, fee_refund_cents, created_ts)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (refund_id, idempotency_key, order_id, req_orig, refund_cny, fee_refund, ts),
                )

                postings = [("REFUND", refund_id, "CHANNEL_RECEIVABLE", "CHANNEL", "CREDIT", refund_cny, ts)]
                for rid, cb in clawbacks:
                    if cb > 0:
                        postings.append(("REFUND", refund_id, "PARTY_PAYABLE", rid, "DEBIT", cb, ts))
                if fee_refund > 0:
                    postings.append(("REFUND", refund_id, "PLATFORM_FEE_REVENUE", "PLATFORM", "DEBIT", fee_refund, ts))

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
                    "locked_rate_micros": locked_rate,
                    "refund_orig_minor": req_orig,
                    "refund_cny_cents": refund_cny,
                    "fee_refund_cents": fee_refund,
                    "clawbacks": [{"recipient_id": rid, "clawed_back_cents": cb} for rid, cb in clawbacks],
                    "order_status": new_status,
                    "duplicate": False,
                }
        finally:
            conn.close()
