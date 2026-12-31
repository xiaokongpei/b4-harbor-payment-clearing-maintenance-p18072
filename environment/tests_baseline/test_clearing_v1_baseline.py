from __future__ import annotations

import pathlib
import sqlite3

from fastapi.testclient import TestClient

from app.api import create_app
from app.db import VirtualClock


def _client(tmp_path: pathlib.Path) -> tuple[TestClient, pathlib.Path]:
    db = tmp_path / "v1_base.sqlite3"
    return TestClient(create_app(db, VirtualClock())), db


def test_b01_healthz(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    assert c.get("/healthz").status_code == 200


def test_b02_register_merchant(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    r = c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 100})
    assert r.status_code == 200 and r.json()["fee_bps"] == 100


def test_b03_v1_cny_capture_fee_and_net(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 60})
    r = c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "m1", "orig_amount_minor": 10000}).json()
    assert r["settlement_cny_cents"] == 10000 and r["platform_fee_cents"] == 60


def test_b04_v1_cny_idempotent_capture(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 50})
    r1 = c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k_dup", "merchant_id": "m1", "orig_amount_minor": 5000}).json()
    r2 = c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k_dup", "merchant_id": "m1", "orig_amount_minor": 5000}).json()
    assert r1["duplicate"] is False and r2["duplicate"] is True


def test_b05_v1_double_entry_balanced(tmp_path: pathlib.Path) -> None:
    c, db = _client(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 75})
    c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "m1", "orig_amount_minor": 8000})
    conn = sqlite3.connect(str(db))
    try:
        d = conn.execute("SELECT SUM(amount_cents) FROM ledger_entries WHERE direction='DEBIT'").fetchone()[0]
        cr = conn.execute("SELECT SUM(amount_cents) FROM ledger_entries WHERE direction='CREDIT'").fetchone()[0]
        assert d == cr == 8000
    finally:
        conn.close()


def test_b06_v1_full_refund_clears_balance(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 100})
    c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "m1", "orig_amount_minor": 10000})
    assert c.get("/v1/parties/m1/balance").json()["available_payout_cents"] == 9900
    assert c.post("/v1/orders/refund", json={"refund_id": "rf1", "idempotency_key": "rk1", "order_id": "o1"}).status_code == 200
    assert c.get("/v1/parties/m1/balance").json()["available_payout_cents"] == 0


def test_b07_v1_duplicate_full_refund_blocked(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 50})
    c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "m1", "orig_amount_minor": 2000})
    assert c.post("/v1/orders/refund", json={"refund_id": "rf1", "idempotency_key": "rk1", "order_id": "o1"}).status_code == 200
    assert c.post("/v1/orders/refund", json={"refund_id": "rf2", "idempotency_key": "rk2", "order_id": "o1"}).status_code == 409


def test_b08_v1_inactive_merchant_forbidden(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m_off", "name": "Off", "fee_bps": 50, "is_active": False})
    assert c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "m_off", "orig_amount_minor": 1000}).status_code == 403


def test_b09_v1_unknown_merchant_404(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    assert c.post("/v1/orders/capture", json={"order_id": "o1", "idempotency_key": "k1", "merchant_id": "ghost", "orig_amount_minor": 1000}).status_code == 404


def test_b10_v1_get_order_detail(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    c.post("/v1/merchants", json={"merchant_id": "m1", "name": "M1", "fee_bps": 0})
    c.post("/v1/orders/capture", json={"order_id": "o_det", "idempotency_key": "k_det", "merchant_id": "m1", "orig_amount_minor": 3500})
    o = c.get("/v1/orders/o_det").json()
    assert o["status"] == "CAPTURED" and o["splits"][0]["allocated_cents"] == 3500


def test_b11_v1_missing_order_404(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    assert c.get("/v1/orders/no_such").status_code == 404


def test_b12_v1_cny_base_fx_quote(tmp_path: pathlib.Path) -> None:
    c, _ = _client(tmp_path)
    r = c.get("/v1/fx/quotes/CNY")
    assert r.status_code == 200 and r.json()["rate_micros"] == 1_000_000
