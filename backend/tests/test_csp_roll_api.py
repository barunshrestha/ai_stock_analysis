"""Put roll persistence and isolation against the dev database. Market data is faked."""

import uuid
from datetime import date, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.auth import CurrentUser
from backend.deps import _db_or_none
from backend.main import app
from backend.services import csp_roll_events, csp_roll_service, csp_roll_store, options_chain_service, stock_service

BASE = "/api/options/csp/roll"
TODAY = date.today()
EXP = TODAY + timedelta(days=10)
LATER = TODAY + timedelta(days=40)
DETAILS = {"account_name": "Main", "account_type": "taxable", "cash_available": 1000,
           "wants_to_own": True, "max_purchase_price": 110, "open_fees": 1.0}
ROLL = {"roll_date": TODAY.isoformat(), "buyback": 3.0, "strike": 95, "expiration": LATER.isoformat(),
        "premium": 3.5, "close_fees": 1.0, "open_fees": 1.0, "roll_kind": "defensive"}


@pytest.fixture
def users(signed_in_user):
    db = _db_or_none()
    if db is None:
        pytest.skip("Database unavailable")
    suffix = uuid.uuid4().hex[:10]
    pair = [CurrentUser(id=f"test_csp_{n}_{suffix}", email=None, role="user") for n in "ab"]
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
    put = {"symbol": "roll", "strike": 100, "expiration": EXP.isoformat(), "contracts": contracts,
           "premium": 2.0, "open_date": (TODAY - timedelta(days=25)).isoformat()}
    return client.post(f"{BASE}/positions", json={**DETAILS, **details, "put": put})


def test_positions_share_account_cash(client, users):
    first = create(client)
    assert first.status_code == 200, first.text
    assert first.json()["symbol"] == "ROLL" and first.json()["cumulative_premium"] == 399
    second = create(client, 1, cash_available=2000, account_value=100000).json()
    assert second["other_symbol_collateral"] == 20000
    create(client, 1, account_name="IRA", account_type="ira", cash_available=50000)

    tid = first.json()["trade_id"]
    again = client.get(f"{BASE}/positions/{tid}").json()
    assert again["cash_available"] == 2000 and again["account_value"] == 100000
    assert again["other_collateral"] == 10000
    assert client.patch(f"{BASE}/positions/{tid}", json={**DETAILS, "max_purchase_price": None}).status_code == 422
    edited = client.patch(f"{BASE}/positions/{tid}", json={**DETAILS, "wants_to_own": False, "max_purchase_price": None})
    assert edited.json()["wants_to_own"] is False
    assert client.patch(f"/api/options/trades/{tid}", json={"strategy_type": "long_put"}).status_code == 422
    assert client.delete(f"/api/options/trades/{tid}").status_code == 200


def test_link_existing_short_put(client, users):
    trade = client.post("/api/options/trades", json={
        "strategy_type": "short_put", "ticker": "ROLL", "contracts": 1,
        "legs": [{"leg_index": 1, "option_type": "put", "side": "sell_to_open", "strike": 50, "premium_per_contract": 1}],
        "executed_at": TODAY.isoformat(), "expiration_date": EXP.isoformat(), "net_credit_debit": 1,
    }).json()
    assert [t["trade_id"] for t in client.get(f"{BASE}/positions").json()["unlinked"]] == [trade["id"]]
    body = {**DETAILS, "trade_id": trade["id"]}
    assert client.post(f"{BASE}/positions", json=body).status_code == 200
    assert client.post(f"{BASE}/positions", json=body).status_code == 409


def test_record_roll_builds_chain_and_updates_cash(client, users):
    tid = create(client).json()["trade_id"]
    url = f"{BASE}/positions/{tid}/record"
    assert client.post(url, json={**ROLL, "contracts": 3}).status_code == 422
    assert client.post(url, json={**ROLL, "strike": 105}).status_code == 422
    res = client.post(url, json=ROLL)
    assert res.status_code == 200, res.text
    new = res.json()
    # 400 - 1 - 600 - 1 + 700 - 1
    assert new["roll_count"] == 1 and new["defensive_roll_count"] == 1 and new["cumulative_premium"] == 497
    assert new["cash_available"] == 1000 + 1000 + 98
    chain = client.get(f"{BASE}/positions/{new['trade_id']}/chain").json()
    assert [link["roll_kind"] for link in chain["links"]] == [None, "defensive"]
    assert client.post(url, json=ROLL).status_code == 409
    assert client.delete(f"/api/options/trades/{tid}").status_code == 409
    assert client.patch(f"/api/options/trades/{new['trade_id']}", json={"contracts": 1}).status_code == 422

    smaller = client.post(f"{BASE}/positions/{new['trade_id']}/record",
                          json={**ROLL, "strike": 90, "expiration": (LATER + timedelta(days=7)).isoformat(),
                                "contracts": 1, "roll_kind": "income"}).json()
    assert smaller["contracts"] == 1 and smaller["roll_count"] == 2 and smaller["defensive_roll_count"] == 1


def test_failed_roll_leaves_trade_open(client, users, monkeypatch):
    tid = create(client).json()["trade_id"]

    def boom(*_a, **_k):
        raise ValueError("boom")

    monkeypatch.setattr(csp_roll_store, "_insert_trade", boom)
    assert client.post(f"{BASE}/positions/{tid}/record", json=ROLL).status_code == 422
    assert client.get(f"/api/options/trades/{tid}").json()["status"] == "open"


def test_cash_in_another_account_does_not_count(client, users, monkeypatch):
    def chain(strike, mid):
        return pd.DataFrame([{"strike": strike, "bid": mid - 0.05, "ask": mid + 0.05, "delta": -0.2,
                              "openInterest": 2000, "impliedVolatility": 0.35}])

    chains = {EXP.isoformat(): chain(100, 1.0), LATER.isoformat(): chain(104, 3.0)}
    monkeypatch.setattr(stock_service, "get_history", lambda *_: pd.DataFrame({"Close": [110.0]}, index=[pd.Timestamp(TODAY)]))
    monkeypatch.setattr(options_chain_service, "get_expirations", lambda _: list(chains))
    monkeypatch.setattr(options_chain_service, "get_puts_chain_cached", lambda _, e: chains[e])
    monkeypatch.setattr(options_chain_service, "get_calls_chain_cached", lambda *_: pd.DataFrame())
    monkeypatch.setattr(csp_roll_events, "get_earnings", lambda *_: csp_roll_events.Earnings(status="not_applicable"))

    poor = create(client, cash_available=100).json()["trade_id"]
    rich = create(client, account_name="Other", cash_available=5000).json()["trade_id"]
    body = {"filters": {"allow_roll_up": True}}
    r = client.post(f"{BASE}/positions/{poor}/analyze", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["rejections"][0]["filter"] == "cash" and r.json()["scanner_profile"]["name"] == "Balanced"
    assert client.post(f"{BASE}/positions/{rich}/analyze", json=body).json()["total_matches"] == 1


def test_alert_once_and_dismiss(client, users, signed_in_user, monkeypatch):
    tid = create(client).json()["trade_id"]
    monkeypatch.setattr(csp_roll_service, "review", lambda _p: [{"trigger": "time", "label": "Time", "reason": "r"}])
    monkeypatch.setattr(csp_roll_service, "analyze", lambda *_a, **_k: {"alerts": csp_roll_service.review(None)})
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
    assert client.patch(f"{BASE}/profiles/{pid}", json={"filters": {"min_score": 200}}).status_code == 422
    assert client.delete(f"{BASE}/profiles/{pid}").status_code == 200


def test_isolation(client, users, signed_in_user):
    tid = create(client).json()["trade_id"]
    pid = client.get(f"{BASE}/profiles").json()["profiles"][0]["id"]
    scanner_id = client.get("/api/options/csp/profiles").json()["profiles"][0]["id"]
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
    mine = create(client).json()["trade_id"]
    assert client.post(f"{BASE}/positions/{mine}/analyze", json={"scanner_profile_id": scanner_id}).status_code == 404
