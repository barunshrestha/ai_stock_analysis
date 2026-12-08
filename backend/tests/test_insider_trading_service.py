"""Insider-trade normalization and rollup. No live Financial Modeling Prep calls."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import insider_trading_service as svc

RAW = [
    {
        "symbol": "aapl",
        "transactionType": "P-Purchase",
        "securitiesTransacted": 100,
        "price": 150.5,
        "reportingName": "Ada Lovelace",
        "typeOfOwner": "officer",
        "transactionDate": "2026-11-01",
        "filingDate": "2026-11-03 00:00:00",
        "securityName": "Common Stock",
        "url": "https://www.sec.gov/Archives/edgar/data/1/a.htm",
    },
    {
        "symbol": "AAPL",
        "transactionType": "P-Purchase",
        "securitiesTransacted": 50,
        "price": 149,
        "reportingName": "Grace Hopper",
        "transactionDate": "2026-11-02",
        "link": "https://www.sec.gov/Archives/edgar/data/1/b.htm",
    },
    {
        "symbol": "MSFT",
        "transactionType": "S-Sale",
        "securitiesTransacted": 10,
        "price": 400,
        "reportingName": "Alan Turing",
        "transactionDate": "2026-10-30",
        "url": "http://insecure.example/filing",
    },
    {
        "symbol": "MSFT",
        "transactionType": "S-Sale",
        "securitiesTransacted": 5,
        "price": 0,
        "reportingName": "Alan Turing",
        "transactionDate": "2026-10-28",
    },
    {
        "symbol": "NVDA",
        "transactionType": "A-Award",
        "securitiesTransacted": 1000,
        "price": 0,
        "reportingName": "Award Grant",
        "transactionDate": "2026-11-01",
    },
    {
        "symbol": "GIFT",
        "transactionType": "G-Gift",
        "securitiesTransacted": 20,
        "price": 10,
        "reportingName": "Donor",
    },
    {"symbol": "", "transactionType": "P-Purchase", "securitiesTransacted": 10, "price": 1},
    {"symbol": "ZERO", "transactionType": "S-Sale", "securitiesTransacted": 0, "price": 10},
    "not-a-row",
]


def test_normalize_keeps_purchases_and_sales_only():
    trades = svc.normalize_trades(RAW)
    assert [(t["symbol"], t["side"]) for t in trades] == [
        ("AAPL", "buy"),
        ("AAPL", "buy"),
        ("MSFT", "sell"),
        ("MSFT", "sell"),
    ]
    first = trades[0]
    assert first["reporting_name"] == "Ada Lovelace"
    assert first["shares"] == 100
    assert first["price"] == 150.5
    assert first["value"] == 15050
    assert first["transaction_date"] == "2026-11-01"
    assert first["filing_date"] == "2026-11-03"
    assert first["filing_url"].startswith("https://www.sec.gov/")
    assert trades[2]["filing_url"] is None
    assert trades[3]["price"] is None
    assert trades[3]["value"] is None


def test_rollup_groups_shares_value_and_latest_date():
    bought, sold = svc.rollup_trades(svc.normalize_trades(RAW))
    assert bought == [
        {
            "symbol": "AAPL",
            "trade_count": 2,
            "shares": 150,
            "value": 22500.0,  # 15050 + 7450
            "latest_transaction_date": "2026-11-02",
        }
    ]
    assert sold == [
        {
            "symbol": "MSFT",
            "trade_count": 2,
            "shares": 15,
            "value": 4000.0,
            "latest_transaction_date": "2026-10-30",
        }
    ]


def test_missing_key_does_not_call_fmp():
    with patch.object(svc, "FMP_API_KEY", ""):
        with patch.object(svc, "_fetch_raw") as fetch:
            with pytest.raises(svc.InsiderTradingError, match="FMP_API_KEY"):
                svc.get_latest(0, 100)
    fetch.assert_not_called()


def test_fetch_failure_hides_the_key_and_is_not_cached():
    class Boom:
        calls = 0

        def get(self, *args, **kwargs):
            self.calls += 1
            raise RuntimeError("timeout apikey=super-secret-key")

    boom = Boom()
    with patch.object(svc, "FMP_API_KEY", "super-secret-key"):
        with patch.object(svc, "_SESSION", boom):
            with pytest.raises(svc.InsiderTradingError) as first:
                svc.get_latest(3, 10)
            with pytest.raises(svc.InsiderTradingError) as second:
                svc.get_latest(3, 10)
    assert "super-secret" not in str(first.value)
    assert "apikey" not in str(first.value).lower()
    assert str(second.value) == str(first.value)
    assert boom.calls == 2


def test_success_is_cached_per_page():
    calls = {"n": 0}

    def fake_fetch(page: int, limit: int) -> list[dict]:
        calls["n"] += 1
        return RAW

    with patch.object(svc, "FMP_API_KEY", "test-key"):
        with patch.object(svc, "_fetch_raw", side_effect=fake_fetch):
            first = svc.get_latest(8, 5)
            second = svc.get_latest(8, 5)
    assert calls["n"] == 1
    assert second == first
    assert first["page"] == 8
    assert first["limit"] == 5
    assert first["has_more"] is True
    assert len(first["trades"]) == 4


def test_short_page_has_no_more():
    with patch.object(svc, "FMP_API_KEY", "test-key"):
        with patch.object(svc, "_fetch_raw", return_value=RAW[:1]):
            payload = svc.get_latest(9, 100)
    assert payload["has_more"] is False
    assert len(payload["trades"]) == 1


def test_fmp_error_object_is_rejected_without_leaking_body():
    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"Error Message": "Invalid API key super-secret-key"}

    class Session:
        def get(self, *args, **kwargs):
            return Response()

    with patch.object(svc, "FMP_API_KEY", "super-secret-key"):
        with patch.object(svc, "_SESSION", Session()):
            with pytest.raises(svc.InsiderTradingError, match="rejected") as exc:
                svc.get_latest(4, 20)
    assert "super-secret" not in str(exc.value)


def test_latest_endpoint_maps_errors_to_503():
    with patch.object(svc, "get_latest", side_effect=svc.InsiderTradingError("Add FMP_API_KEY to your .env and restart the API.")):
        res = TestClient(app).get("/api/insiders/latest")
    assert res.status_code == 503
    assert res.json()["detail"] == "Add FMP_API_KEY to your .env and restart the API."
