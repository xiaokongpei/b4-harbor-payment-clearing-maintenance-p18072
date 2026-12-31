from __future__ import annotations

import pathlib
import sqlite3

from fastapi.testclient import TestClient

from app.api import create_app
from app.db import VirtualClock


def _setup(tmp_path: pathlib.Path, name: str = "maint.sqlite3") -> tuple[TestClient, pathlib.Path, VirtualClock]:
    db_file = tmp_path / name
    clk = VirtualClock()
    app = create_app(db_file, clk)
    return TestClient(app), db_file, clk


def _db(db_file: pathlib.Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    return conn


# ==================== 01..12: Legacy v1 Regression ====================

def test_01_baseline_healthz(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    assert c.get("/healthz").status_code == 200


def test_02_baseline_register_merchant(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    r = c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 100})
    assert r.status_code == 200 and r.json()["fee_bps"] == 100


def test_03_baseline_v1_cny_capture_fee(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 60})
    r = c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "m1", "orig_amount_minor": 10000}).json()
    assert r["settlement_cny_cents"] == 10000 and r["platform_fee_cents"] == 60


def test_04_baseline_v1_idempotent_capture(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 50})
    r1 = c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "kd", "merchant_id": "m1", "orig_amount_minor": 5000}).json()
    r2 = c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "kd", "merchant_id": "m1", "orig_amount_minor": 5000}).json()
    assert r1["duplicate"] is False and r2["duplicate"] is True


def test_05_baseline_v1_double_entry_balanced(tmp_path: pathlib.Path) -> None:
    c, db, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 75})
    c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "m1", "orig_amount_minor": 8000})
    conn = _db(db)
    try:
        d = conn.execute("SELECT SUM(amount_cents) FROM ledger_entries WHERE direction='DEBIT'").fetchone()[0]
        cr = conn.execute("SELECT SUM(amount_cents) FROM ledger_entries WHERE direction='CREDIT'").fetchone()[0]
        assert d == cr == 8000
    finally:
        conn.close()


def test_06_baseline_v1_full_refund(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 100})
    c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "m1", "orig_amount_minor": 10000})
    assert c.post("/v1/orders/refund", json={"refund_id": "r1", "idempotency_key": "rk1", "order_id": "o1"}).status_code == 200
    assert c.get("/v1/parties/m1/balance").json()["available_payout_cents"] == 0


def test_07_baseline_v1_duplicate_refund_rejected(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 50})
    c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "m1", "orig_amount_minor": 2000})
    assert c.post("/v1/orders/refund", json={"refund_id": "r1", "idempotency_key": "rk1", "order_id": "o1"}).status_code == 200
    assert c.post("/v1/orders/refund", json={"refund_id": "r2", "idempotency_key": "rk2", "order_id": "o1"}).status_code == 409


def test_08_baseline_v1_inactive_merchant_forbidden(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "mo", "name": "Off", "fee_bps": 50, "is_active": False})
    assert c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "mo", "orig_amount_minor": 1000}).status_code == 403


def test_09_baseline_v1_missing_merchant_404(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    assert c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "none", "orig_amount_minor": 1000}).status_code == 404


def test_10_baseline_v1_order_detail(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 0})
    c.post("/v1/orders/capture", json={"order_id": "od", "idempotency_key": "kd", "merchant_id": "m1", "orig_amount_minor": 3500})
    assert c.get("/v1/orders/od").json()["splits"][0]["allocated_cents"] == 3500


def test_11_baseline_v1_missing_order_404(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    assert c.get("/v1/orders/missing").status_code == 404


def test_12_baseline_v1_cny_quote(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    assert c.get("/v1/fx/quotes/CNY").json()["rate_micros"] == 1_000_000


# ==================== 13..18: M1/R1 Multi-Currency FX & Locked-Rate Refunds ====================

def test_13_m1_usd_capture_converts_and_locks_fx_quote(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_fx", "name": "FX", "fee_bps": 100})
    q = c.post("/v1/fx/quotes", json={"quote_id": "Q_USD_1", "currency": "USD", "rate_micros": 7_200_000})
    assert q.status_code == 200

    # $100.00 (10000 cents) * 7.20 = 72000 CNY cents; 1% fee = 720; net = 71280
    cap = c.post("/v1/orders/capture", json={
        "order_id": "o_usd_1", "idempotency_key": "ku_1", "merchant_id": "m_fx",
        "orig_amount_minor": 10000, "orig_currency": "USD",
    })
    assert cap.status_code == 200
    body = cap.json()
    assert body["locked_rate_micros"] == 7_200_000
    assert body["settlement_cny_cents"] == 72000 and body["platform_fee_cents"] == 720


def test_14_m1_refund_uses_original_locked_fx_rate_not_drifted_spot_rate(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_lock", "name": "Lock", "fee_bps": 0})
    c.post("/v1/fx/quotes", json={"quote_id": "Q_USD_T0", "currency": "USD", "rate_micros": 7_100_000})
    c.post("/v1/orders/capture", json={
        "order_id": "o_lock", "idempotency_key": "kl_1", "merchant_id": "m_lock",
        "orig_amount_minor": 10000, "orig_currency": "USD",
    })
    # Spot FX surges to 8.00 before refund!
    c.post("/v1/fx/quotes", json={"quote_id": "Q_USD_T1", "currency": "USD", "rate_micros": 8_000_000})

    # Partial refund of $50.00 MUST settle at locked 7.10 (35500 CNY cents), NOT 8.00 (40000)!
    rf = c.post("/v1/orders/refund", json={
        "refund_id": "rf_lock_1", "idempotency_key": "rkl_1", "order_id": "o_lock", "refund_orig_minor": 5000,
    })
    assert rf.status_code == 200
    body = rf.json()
    assert body["locked_rate_micros"] == 7_100_000
    assert body["refund_cny_cents"] == 35500


def test_15_m1_multi_step_partial_fx_refund_clears_exact_settlement_cents(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_part", "name": "Part", "fee_bps": 50})
    # Odd FX rate 7.133900 -> 3333 USD cents => 23777 CNY cents (per-step floor 3*7925=23775 loses 2 cents!)
    c.post("/v1/fx/quotes", json={"quote_id": "Q_ODD", "currency": "USD", "rate_micros": 7_133_900})
    cap = c.post("/v1/orders/capture", json={
        "order_id": "o_odd", "idempotency_key": "ko_1", "merchant_id": "m_part",
        "orig_amount_minor": 3333, "orig_currency": "USD",
    }).json()
    total_cny = cap["settlement_cny_cents"]

    r1 = c.post("/v1/orders/refund", json={"refund_id": "ro1", "idempotency_key": "rko1", "order_id": "o_odd", "refund_orig_minor": 1111}).json()
    r2 = c.post("/v1/orders/refund", json={"refund_id": "ro2", "idempotency_key": "rko2", "order_id": "o_odd", "refund_orig_minor": 1111}).json()
    r3 = c.post("/v1/orders/refund", json={"refund_id": "ro3", "idempotency_key": "rko3", "order_id": "o_odd", "refund_orig_minor": 1111}).json()
    assert r1["refund_cny_cents"] + r2["refund_cny_cents"] + r3["refund_cny_cents"] == total_cny
    assert c.get("/v1/parties/m_part/balance").json()["available_payout_cents"] == 0


def test_16_m1_over_refund_blocked_with_409(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_ov", "name": "Ov", "fee_bps": 100})
    c.post("/v1/fx/quotes", json={"quote_id": "Q_EUR", "currency": "EUR", "rate_micros": 7_800_000})
    c.post("/v1/orders/capture", json={
        "order_id": "o_ov", "idempotency_key": "kov", "merchant_id": "m_ov",
        "orig_amount_minor": 1000, "orig_currency": "EUR",
    })
    assert c.post("/v1/orders/refund", json={"refund_id": "rov1", "idempotency_key": "rkov1", "order_id": "o_ov", "refund_orig_minor": 700}).status_code == 200
    assert c.post("/v1/orders/refund", json={"refund_id": "rov2", "idempotency_key": "rkov2", "order_id": "o_ov", "refund_orig_minor": 400}).status_code == 409


def test_17_m1_unknown_currency_returns_404_and_invalid_cny_rate_400(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_uk", "name": "UK", "fee_bps": 50})
    assert c.post("/v1/fx/quotes", json={"quote_id": "BAD_CNY", "currency": "CNY", "rate_micros": 2_000_000}).status_code == 400
    assert c.post("/v1/orders/capture", json={
        "order_id": "o_gbp", "idempotency_key": "kgbp", "merchant_id": "m_uk",
        "orig_amount_minor": 1000, "orig_currency": "GBP",
    }).status_code == 404


def test_18_m1_explicit_fx_quote_id_respected_over_newer_quote(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_eq", "name": "EQ", "fee_bps": 0})
    c.post("/v1/fx/quotes", json={"quote_id": "Q_HKD_OLD", "currency": "HKD", "rate_micros": 920_000})
    c.post("/v1/fx/quotes", json={"quote_id": "Q_HKD_NEW", "currency": "HKD", "rate_micros": 950_000})
    cap = c.post("/v1/orders/capture", json={
        "order_id": "o_hkd", "idempotency_key": "khkd", "merchant_id": "m_eq",
        "orig_amount_minor": 10000, "orig_currency": "HKD", "fx_quote_id": "Q_HKD_OLD",
    }).json()
    assert cap["fx_quote_id"] == "Q_HKD_OLD" and cap["settlement_cny_cents"] == 9200


# ==================== 19..24: M2/R2 Multi-Party Split Clearing & Proportional Clawback ====================

def test_19_m2_multi_party_split_conserves_exact_settlement_cents(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_sp", "name": "Primary", "fee_bps": 200})  # 2% platform
    sr = c.post("/v1/splits/rules", json={
        "merchant_id": "m_sp",
        "recipients": [
            {"recipient_id": "sub_a", "share_bps": 3000},  # 30%
            {"recipient_id": "aff_b", "share_bps": 1500},  # 15%
        ],
    })
    assert sr.status_code == 200 and sr.json()["primary_remainder_bps"] == 5300

    # Prime odd amount 10007 CNY cents -> exact conservation across fee + 3 recipients
    cap = c.post("/v1/orders/capture", json={
        "order_id": "o_sp1", "idempotency_key": "ksp1", "merchant_id": "m_sp", "orig_amount_minor": 10007,
    }).json()
    split_sum = sum(s["allocated_cents"] for s in cap["splits"])
    assert split_sum + cap["platform_fee_cents"] == 10007
    assert c.get("/v1/parties/sub_a/balance").json()["available_payout_cents"] == 3002
    assert c.get("/v1/parties/aff_b/balance").json()["available_payout_cents"] == 1501


def test_20_m2_split_bps_exceeding_10000_rejected(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_ovsp", "name": "P", "fee_bps": 500})
    r = c.post("/v1/splits/rules", json={
        "merchant_id": "m_ovsp",
        "recipients": [
            {"recipient_id": "sub_1", "share_bps": 6000},
            {"recipient_id": "sub_2", "share_bps": 4000},
        ],
    })
    assert r.status_code == 400


def test_21_m2_fx_capture_coupled_with_split_and_multi_step_partial_clawback(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_fxsp", "name": "FXSP", "fee_bps": 100})
    c.post("/v1/fx/quotes", json={"quote_id": "Q_USD_SP", "currency": "USD", "rate_micros": 7_250_000})
    c.post("/v1/splits/rules", json={
        "merchant_id": "m_fxsp",
        "recipients": [
            {"recipient_id": "supplier_1", "share_bps": 6000},
            {"recipient_id": "promoter_1", "share_bps": 1000},
        ],
    })
    # $100 -> 72500 CNY cents
    c.post("/v1/orders/capture", json={
        "order_id": "o_fxsp", "idempotency_key": "kfxsp", "merchant_id": "m_fxsp",
        "orig_amount_minor": 10000, "orig_currency": "USD",
    })
    # 3 partial refunds ($33.33 + $33.33 + $33.34 = $100.00) must zero ALL 3 split parties with 0 drift!
    for idx, amt in enumerate([3333, 3333, 3334], start=1):
        rf = c.post("/v1/orders/refund", json={
            "refund_id": f"rf_sp_{idx}", "idempotency_key": f"rksp_{idx}", "order_id": "o_fxsp", "refund_orig_minor": amt,
        })
        assert rf.status_code == 200

    for party in ("m_fxsp", "supplier_1", "promoter_1"):
        assert c.get(f"/v1/parties/{party}/balance").json()["available_payout_cents"] == 0


def test_22_m2_partial_refund_proportionally_claws_back_each_recipient(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_p2", "name": "P2", "fee_bps": 0})
    c.post("/v1/splits/rules", json={
        "merchant_id": "m_p2",
        "recipients": [{"recipient_id": "partner_x", "share_bps": 4000}],
    })
    c.post("/v1/orders/capture", json={"order_id": "o_p2", "idempotency_key": "kp2", "merchant_id": "m_p2", "orig_amount_minor": 10000})
    # Refund 25% (2500 cents) -> partner_x drops 4000 -> 3000, m_p2 drops 6000 -> 4500
    rf = c.post("/v1/orders/refund", json={"refund_id": "rp2", "idempotency_key": "rkp2", "order_id": "o_p2", "refund_orig_minor": 2500})
    assert rf.status_code == 200
    assert c.get("/v1/parties/partner_x/balance").json()["available_payout_cents"] == 3000
    assert c.get("/v1/parties/m_p2/balance").json()["available_payout_cents"] == 4500


def test_23_m2_duplicate_split_recipient_or_self_split_rejected(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_self", "name": "Self", "fee_bps": 100})
    assert c.post("/v1/splits/rules", json={"merchant_id": "m_self", "recipients": [{"recipient_id": "m_self", "share_bps": 1000}]}).status_code == 400
    assert c.post("/v1/splits/rules", json={"merchant_id": "m_self", "recipients": [{"recipient_id": "r1", "share_bps": 500}, {"recipient_id": "r1", "share_bps": 500}]}).status_code == 400


def test_24_m2_refund_idempotency_prevents_double_clawback(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_ri", "name": "RI", "fee_bps": 0})
    c.post("/v1/splits/rules", json={"merchant_id": "m_ri", "recipients": [{"recipient_id": "sub_ri", "share_bps": 5000}]})
    c.post("/v1/orders/capture", json={"order_id": "o_ri", "idempotency_key": "kri", "merchant_id": "m_ri", "orig_amount_minor": 4000})
    r1 = c.post("/v1/orders/refund", json={"refund_id": "rf_ri", "idempotency_key": "rk_same", "order_id": "o_ri", "refund_orig_minor": 1000}).json()
    r2 = c.post("/v1/orders/refund", json={"refund_id": "rf_ri_2", "idempotency_key": "rk_same", "order_id": "o_ri", "refund_orig_minor": 1000}).json()
    assert r1["duplicate"] is False and r2["duplicate"] is True
    assert c.get("/v1/parties/sub_ri/balance").json()["available_payout_cents"] == 1500


# ==================== 25..30: M3/R3 Chargeback Dispute Reserve Freeze & Lifecycle ====================

def test_25_m3_open_dispute_freezes_merchant_available_balance(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_cb", "name": "CB", "fee_bps": 0})
    c.post("/v1/orders/capture", json={"order_id": "o_cb1", "idempotency_key": "kcb1", "merchant_id": "m_cb", "orig_amount_minor": 10000})
    d = c.post("/v1/disputes", json={"dispute_id": "D_01", "order_id": "o_cb1", "dispute_cny_cents": 6000})
    assert d.status_code == 200 and d.json()["status"] == "OPENED"

    bal = c.get("/v1/parties/m_cb/balance").json()
    assert bal["ledger_net_cents"] == 10000
    assert bal["frozen_cents"] == 6000
    assert bal["available_payout_cents"] == 4000


def test_26_m3_won_dispute_releases_frozen_reserve(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_won", "name": "Won", "fee_bps": 0})
    c.post("/v1/orders/capture", json={"order_id": "o_won", "idempotency_key": "kwon", "merchant_id": "m_won", "orig_amount_minor": 10000})
    c.post("/v1/disputes", json={"dispute_id": "D_WON", "order_id": "o_won", "dispute_cny_cents": 8000})
    assert c.post("/v1/disputes/D_WON/evidence", json={"evidence_ref": "POD_SIGNED_123"}).status_code == 200
    res = c.post("/v1/disputes/D_WON/resolve", json={"outcome": "WON"})
    assert res.status_code == 200 and res.json()["debited_cents"] == 0

    bal = c.get("/v1/parties/m_won/balance").json()
    assert bal["frozen_cents"] == 0 and bal["available_payout_cents"] == 10000


def test_27_m3_lost_dispute_debits_principal_plus_fee_and_blocks_subsequent_refund(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_lost", "name": "Lost", "fee_bps": 0})
    c.post("/v1/orders/capture", json={"order_id": "o_lost", "idempotency_key": "klost", "merchant_id": "m_lost", "orig_amount_minor": 10000})
    c.post("/v1/disputes", json={"dispute_id": "D_LOST", "order_id": "o_lost", "dispute_cny_cents": 7000, "dispute_fee_cents": 1500})
    res = c.post("/v1/disputes/D_LOST/resolve", json={"outcome": "LOST"}).json()
    assert res["debited_cents"] == 8500

    bal = c.get("/v1/parties/m_lost/balance").json()
    assert bal["frozen_cents"] == 0 and bal["available_payout_cents"] == 1500
    # Further refund on LOST-chargeback order MUST be rejected with 409!
    assert c.post("/v1/orders/refund", json={"refund_id": "rf_after_lost", "idempotency_key": "rklost", "order_id": "o_lost", "refund_orig_minor": 1000}).status_code == 409


def test_28_m3_dispute_exceeding_unrefunded_amount_or_duplicate_active_blocked(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_dlim", "name": "DLim", "fee_bps": 0})
    c.post("/v1/orders/capture", json={"order_id": "o_dlim", "idempotency_key": "kdlim", "merchant_id": "m_dlim", "orig_amount_minor": 5000})
    c.post("/v1/orders/refund", json={"refund_id": "r_dlim", "idempotency_key": "rkdlim", "order_id": "o_dlim", "refund_orig_minor": 3000})
    # Remaining unrefunded = 2000; disputing 2500 MUST fail with 409!
    assert c.post("/v1/disputes", json={"dispute_id": "D_BIG", "order_id": "o_dlim", "dispute_cny_cents": 2500}).status_code == 409
    assert c.post("/v1/disputes", json={"dispute_id": "D_OK", "order_id": "o_dlim", "dispute_cny_cents": 2000}).status_code == 200
    assert c.post("/v1/disputes", json={"dispute_id": "D_DUP", "order_id": "o_dlim", "dispute_cny_cents": 500}).status_code == 409


def test_29_m3_illegal_state_transitions_after_final_resolution_blocked(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_st", "name": "St", "fee_bps": 0})
    c.post("/v1/orders/capture", json={"order_id": "o_st", "idempotency_key": "kst", "merchant_id": "m_st", "orig_amount_minor": 4000})
    c.post("/v1/disputes", json={"dispute_id": "D_ST", "order_id": "o_st", "dispute_cny_cents": 2000})
    assert c.post("/v1/disputes/D_ST/resolve", json={"outcome": "WON"}).status_code == 200
    assert c.post("/v1/disputes/D_ST/resolve", json={"outcome": "LOST"}).status_code == 409
    assert c.post("/v1/disputes/D_ST/evidence", json={"evidence_ref": "LATE_DOC"}).status_code == 409


def test_30_m3_active_dispute_blocks_refund_violating_reserve_headroom(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_hr", "name": "HR", "fee_bps": 0})
    c.post("/v1/orders/capture", json={"order_id": "o_hr", "idempotency_key": "khr", "merchant_id": "m_hr", "orig_amount_minor": 10000})
    c.post("/v1/disputes", json={"dispute_id": "D_HR", "order_id": "o_hr", "dispute_cny_cents": 7000})
    # Trying to refund 4000 leaves only 6000 < 7000 disputed -> MUST block with 409!
    assert c.post("/v1/orders/refund", json={"refund_id": "rf_hr_bad", "idempotency_key": "rkhr1", "order_id": "o_hr", "refund_orig_minor": 4000}).status_code == 409
    assert c.post("/v1/orders/refund", json={"refund_id": "rf_hr_ok", "idempotency_key": "rkhr2", "order_id": "o_hr", "refund_orig_minor": 3000}).status_code == 200


# ==================== 31..36: M4/R4 T+1 Cutoff Payout, Carryover & 3-Way Conservation Audit ====================

def test_31_m4_payout_batch_isolates_frozen_dispute_funds_and_pays_split_recipients(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_po", "name": "PO", "fee_bps": 100})
    c.post("/v1/splits/rules", json={"merchant_id": "m_po", "recipients": [{"recipient_id": "sub_po", "share_bps": 2000}]})
    # 10000 cents -> fee 100, sub_po 2000, m_po 7900
    c.post("/v1/orders/capture", json={"order_id": "o_po", "idempotency_key": "kpo", "merchant_id": "m_po", "orig_amount_minor": 10000})
    # Freeze 3000 on m_po -> m_po available = 4900, sub_po available = 2000
    c.post("/v1/disputes", json={"dispute_id": "D_PO", "order_id": "o_po", "dispute_cny_cents": 3000})

    batch = c.post("/v1/payouts/run", json={"payout_batch_key": "PAYOUT_2026_12_31"})
    assert batch.status_code == 200
    b = batch.json()
    paid_map = {t["party_id"]: t["amount_cents"] for t in b["transfers"]}
    assert paid_map == {"m_po": 4900, "sub_po": 2000}
    assert b["total_payout_cents"] == 6900


def test_32_m4_negative_balance_carryover_prevents_negative_payout_and_offsets_next_sale(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_neg", "name": "Neg", "fee_bps": 0})
    c.post("/v1/orders/capture", json={"order_id": "o_neg1", "idempotency_key": "kn1", "merchant_id": "m_neg", "orig_amount_minor": 5000})
    # Pay out full 5000 first
    b1 = c.post("/v1/payouts/run", json={"payout_batch_key": "B_DAY1"}).json()
    assert b1["total_payout_cents"] == 5000

    # Later chargeback LOST for 5000 + 1500 dispute fee -> available_payout_cents = -6500!
    c.post("/v1/disputes", json={"dispute_id": "D_NEG", "order_id": "o_neg1", "dispute_cny_cents": 5000, "dispute_fee_cents": 1500})
    c.post("/v1/disputes/D_NEG/resolve", json={"outcome": "LOST"})
    assert c.get("/v1/parties/m_neg/balance").json()["available_payout_cents"] == -6500

    # Day 2 payout must skip negative merchant (zero negative transfer!)
    b2 = c.post("/v1/payouts/run", json={"payout_batch_key": "B_DAY2"}).json()
    assert b2["total_payout_cents"] == 0 and b2["skipped_nonpositive_count"] == 1

    # Day 3 merchant earns 10000 -> deficit -6500 automatically offset, paying exact 3500!
    c.post("/v1/orders/capture", json={"order_id": "o_neg2", "idempotency_key": "kn2", "merchant_id": "m_neg", "orig_amount_minor": 10000})
    b3 = c.post("/v1/payouts/run", json={"payout_batch_key": "B_DAY3"}).json()
    assert b3["total_payout_cents"] == 3500


def test_33_m4_payout_batch_idempotency_zero_double_disbursement(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_pi", "name": "PI", "fee_bps": 0})
    c.post("/v1/orders/capture", json={"order_id": "o_pi", "idempotency_key": "kpi", "merchant_id": "m_pi", "orig_amount_minor": 7500})
    p1 = c.post("/v1/payouts/run", json={"payout_batch_key": "B_SAME"}).json()
    p2 = c.post("/v1/payouts/run", json={"payout_batch_key": "B_SAME"}).json()
    assert p1["duplicate"] is False and p2["duplicate"] is True
    assert c.get("/v1/parties/m_pi/balance").json()["already_paid_cents"] == 7500


def test_34_m4_three_way_conservation_audit_detects_ledger_and_split_tampering(tmp_path: pathlib.Path) -> None:
    c, db, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_aud", "name": "Aud", "fee_bps": 100})
    c.post("/v1/splits/rules", json={"merchant_id": "m_aud", "recipients": [{"recipient_id": "sub_aud", "share_bps": 2500}]})
    c.post("/v1/orders/capture", json={"order_id": "o_aud", "idempotency_key": "kaud", "merchant_id": "m_aud", "orig_amount_minor": 10000})

    ok = c.get("/v1/reconcile/audit").json()
    assert ok["conserved"] is True and ok["drift_cents"] == 0

    conn = _db(db)
    try:
        conn.execute("UPDATE order_splits SET allocated_cents = allocated_cents + 5 WHERE recipient_id = 'sub_aud'")
        conn.commit()
    finally:
        conn.close()

    bad = c.get("/v1/reconcile/audit").json()
    assert bad["conserved"] is False and bad["drift_cents"] > 0


def test_35_m4_cli_payout_and_audit_entrypoints(tmp_path: pathlib.Path) -> None:
    import os
    import subprocess
    import sys

    c, db, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_cli", "name": "CLI", "fee_bps": 50})
    c.post("/v1/orders/capture", json={"order_id": "o_cli", "idempotency_key": "kcli", "merchant_id": "m_cli", "orig_amount_minor": 4000})

    app_root = pathlib.Path(__file__).resolve().parents[1] / "environment"
    ws = pathlib.Path(os.environ.get("WORKSPACE_DIR", str(app_root)))
    env = dict(os.environ, PYTHONPATH=str(ws))
    p1 = subprocess.run([sys.executable, "-m", "app.cli", "--db", str(db), "payout", "--batch-key", "CLI_B1"], env=env, capture_output=True, text=True)
    assert p1.returncode == 0 and '"total_payout_cents": 3980' in p1.stdout
    p2 = subprocess.run([sys.executable, "-m", "app.cli", "--db", str(db), "audit"], env=env, capture_output=True, text=True)
    assert p2.returncode == 0 and '"conserved": true' in p2.stdout


def test_36_m4_end_to_end_full_4_round_evolution_conservation(tmp_path: pathlib.Path) -> None:
    c, _, _ = _setup(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_e2e", "name": "Global", "fee_bps": 150})
    c.post("/v1/fx/quotes", json={"quote_id": "Q_USD_E2E", "currency": "USD", "rate_micros": 7_220_000})
    c.post("/v1/fx/quotes", json={"quote_id": "Q_EUR_E2E", "currency": "EUR", "rate_micros": 7_850_000})
    c.post("/v1/splits/rules", json={
        "merchant_id": "m_e2e",
        "recipients": [
            {"recipient_id": "vendor_1", "share_bps": 5000},
            {"recipient_id": "agent_1", "share_bps": 850},
        ],
    })
    # Order 1: $200 USD, partial refund $50 after FX shifts, then WON dispute on remaining
    c.post("/v1/orders/capture", json={"order_id": "e1", "idempotency_key": "ke1", "merchant_id": "m_e2e", "orig_amount_minor": 20000, "orig_currency": "USD"})
    c.post("/v1/fx/quotes", json={"quote_id": "Q_USD_LATER", "currency": "USD", "rate_micros": 7_500_000})
    c.post("/v1/orders/refund", json={"refund_id": "re1", "idempotency_key": "rke1", "order_id": "e1", "refund_orig_minor": 5000})
    c.post("/v1/disputes", json={"dispute_id": "DE1", "order_id": "e1", "dispute_cny_cents": 30000})
    c.post("/v1/disputes/DE1/evidence", json={"evidence_ref": "INV_001"})
    c.post("/v1/disputes/DE1/resolve", json={"outcome": "WON"})

    # Order 2: 100 EUR, partial LOST dispute 20000 + fee 1500
    c.post("/v1/orders/capture", json={"order_id": "e2", "idempotency_key": "ke2", "merchant_id": "m_e2e", "orig_amount_minor": 10000, "orig_currency": "EUR"})
    c.post("/v1/disputes", json={"dispute_id": "DE2", "order_id": "e2", "dispute_cny_cents": 20000, "dispute_fee_cents": 1500})
    c.post("/v1/disputes/DE2/resolve", json={"outcome": "LOST"})

    # Run T+1 payout & verify 3-way 0-cent conservation!
    pay = c.post("/v1/payouts/run", json={"payout_batch_key": "E2E_PAYOUT"}).json()
    assert pay["total_payout_cents"] > 0 and pay["paid_parties_count"] == 3
    audit = c.get("/v1/reconcile/audit").json()
    assert audit["conserved"] is True and audit["drift_cents"] == 0 and audit["over_clawback_count"] == 0
