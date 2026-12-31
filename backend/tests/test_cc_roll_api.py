"""Roll analyzer persistence and isolation against the dev database. Market data is faked."""

import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.auth import CurrentUser
from backend.deps import _db_or_none
from backend.main import app
from backend.services import cc_roll_service, cc_roll_store

BASE = "/api/options/cc/roll"
TODAY = date.today()
EXP = TODAY + timedelta(days=10)
LATER = TODAY + timedelta(days=40)
DETAILS = {"account_name": "Main", "account_type": "taxable", "shares_owned": 300, "cost_basis": 80,
           "goal": "keep_shares", "open_fees": 1.0}
ROLL = {"roll_date": TODAY.isoformat(), "buyback": 3.0, "strike": 105, "expiration": LATER.isoformat(),
        "premium": 3.5, "close_fees": 1.0, "open_fees": 1.0}


@pytest.fixture
def users(signed_in_user):
    db = _db_or_none()
    if db is None:
        pytest.skip("Database unavailable")
    suffix = uuid.uuid4().hex[:10]
    pair = [CurrentUser(id=f"test_roll_{n}_{suffix}", email=None, role="user") for n in "ab"]
    for u in pair:
        db.upsert_user(u.id, None)
    signed_in_user.user = pair[0]
    yield pair
    with db.engine.begin() as conn:
        conn.execute(text("DELETE FROM users WHERE id IN (:a, :b)"), {"a": pair[0].id, "b": pair[1].id})


@pytest.fixture
def client():
    return TestClient(app)


def create(client, contracts=2, **details):
    call = {"symbol": "roll", "strike": 100, "expiration": EXP.isoformat(), "contracts": contracts,
            "premium": 2.0, "open_date": (TODAY - timedelta(days=25)).isoformat()}
    return client.post(f"{BASE}/positions", json={**DETAILS, **details, "call": call})


def test_coverage_is_per_account(client, users):
    first = create(client)
    assert first.status_code == 200, first.text
    assert first.json()["symbol"] == "ROLL" and first.json()["cumulative_premium"] == 399
    over = create(client)
    assert over.status_code == 422 and "cover 3" in over.json()["detail"]
    assert create(client, account_name="IRA", account_type="ira").status_code == 200
    assert len(client.get("/api/options/trades").json()["trades"]) == 2

    tid = first.json()["trade_id"]
    assert client.patch(f"{BASE}/positions/{tid}", json={**DETAILS, "shares_owned": 150}).status_code == 422
    assert client.get(f"{BASE}/positions/{tid}").json()["shares_owned"] == 300
    assert client.patch(f"/api/options/trades/{tid}", json={"contracts": 4}).status_code == 422
    assert client.patch(f"/api/options/trades/{tid}", json={"contracts": 3}).status_code == 200
    assert client.patch(f"/api/options/trades/{tid}", json={"strategy_type": "short_call"}).status_code == 422
    assert client.delete(f"/api/options/trades/{tid}").status_code == 200


def test_link_existing_journal_trade(client, users):
    trade = client.post("/api/options/trades", json={
        "strategy_type": "covered_call", "ticker": "ROLL", "contracts": 1,
        "legs": [{"leg_index": 1, "option_type": "call", "side": "sell_to_open", "strike": 50, "premium_per_contract": 1}],
        "executed_at": TODAY.isoformat(), "expiration_date": EXP.isoformat(), "net_credit_debit": 1,
    }).json()
    assert [t["trade_id"] for t in client.get(f"{BASE}/positions").json()["unlinked"]] == [trade["id"]]
    body = {**DETAILS, "trade_id": trade["id"]}
    assert client.post(f"{BASE}/positions", json=body).status_code == 200
    assert client.post(f"{BASE}/positions", json=body).status_code == 409


def test_record_roll_builds_chain(client, users):
    tid = create(client).json()["trade_id"]
    res = client.post(f"{BASE}/positions/{tid}/record", json=ROLL)
    assert res.status_code == 200, res.text
    new = res.json()
    # 400 - 1 - 600 - 1 + 700 - 1
    assert new["roll_count"] == 1 and new["cumulative_premium"] == 497
    assert client.get(f"/api/options/trades/{tid}").json()["realized_pnl"] == -200
    chain = client.get(f"{BASE}/positions/{new['trade_id']}/chain").json()
    assert [link["trade_id"] for link in chain["links"]] == [tid, new["trade_id"]]
    assert client.post(f"{BASE}/positions/{tid}/record", json=ROLL).status_code == 409
    assert client.delete(f"/api/options/trades/{tid}").status_code == 409
    assert client.patch(f"/api/options/trades/{new['trade_id']}", json={"contracts": 1}).status_code == 422


def test_failed_roll_leaves_trade_open(client, users, monkeypatch):
    tid = create(client).json()["trade_id"]

    def boom(*_a, **_k):
        raise ValueError("boom")

    monkeypatch.setattr(cc_roll_store, "_insert_trade", boom)
    assert client.post(f"{BASE}/positions/{tid}/record", json=ROLL).status_code == 422
    assert client.get(f"/api/options/trades/{tid}").json()["status"] == "open"


def test_alert_once_and_dismiss(client, users, signed_in_user, monkeypatch):
    tid = create(client).json()["trade_id"]
    monkeypatch.setattr(cc_roll_service, "review", lambda _p: [{"trigger": "time", "label": "Time", "reason": "r"}])
    monkeypatch.setattr(cc_roll_service, "analyze", lambda *_a, **_k: {"alerts": cc_roll_service.review(None)})
    first = client.get(f"{BASE}/alerts").json()["alerts"]
    assert client.get(f"{BASE}/alerts").json()["alerts"] == first
    assert client.post(f"{BASE}/positions/{tid}/analyze", json={}).json()["alerts"] == first

    signed_in_user.user = users[1]
    assert client.post(f"{BASE}/alerts/{first[0]['id']}/dismiss").status_code == 404
    signed_in_user.user = users[0]
    assert client.post(f"{BASE}/alerts/{first[0]['id']}/dismiss").status_code == 200
    assert client.get(f"{BASE}/alerts").json()["alerts"] == []


def test_profiles(client, users):
    profiles = client.get(f"{BASE}/profiles").json()["profiles"]
    assert [p["name"] for p in profiles] == ["Conservative", "Balanced", "Aggressive"]
    body = {"name": "Mine", "filters": {**profiles[0]["filters"], "min_score": 10}}
    pid = client.post(f"{BASE}/profiles", json=body).json()["id"]
    assert client.post(f"{BASE}/profiles", json=body).status_code == 409
    assert client.patch(f"{BASE}/profiles/{pid}", json={"name": "Renamed"}).json()["name"] == "Renamed"
    bad = {"filters": {**body["filters"], "delta_min": 0.9}}
    assert client.patch(f"{BASE}/profiles/{pid}", json=bad).status_code == 422
    assert client.delete(f"{BASE}/profiles/{pid}").status_code == 200


def test_isolation(client, users, signed_in_user):
    tid = create(client).json()["trade_id"]
    pid = client.get(f"{BASE}/profiles").json()["profiles"][0]["id"]
    signed_in_user.user = users[1]
    assert client.get(f"{BASE}/positions").json() == {"positions": [], "unlinked": [], "accounts": []}
    url = f"{BASE}/positions/{tid}"
    assert client.get(url).status_code == 404
    assert client.get(f"{url}/chain").status_code == 404
    assert client.patch(url, json=DETAILS).status_code == 404
    assert client.post(f"{url}/analyze", json={}).status_code == 404
    assert client.post(f"{url}/record", json=ROLL).status_code == 404
    assert client.post(f"{BASE}/positions", json={**DETAILS, "trade_id": tid}).status_code == 404
    assert client.patch(f"{BASE}/profiles/{pid}", json={"name": "x"}).status_code == 404
    assert client.delete(f"{BASE}/profiles/{pid}").status_code == 404
