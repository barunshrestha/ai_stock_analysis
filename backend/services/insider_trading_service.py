"""Latest Form 4 purchases and sales from Financial Modeling Prep.

The API key stays on the server. Error text returned to callers must never
include the key or the request URL.
"""

from __future__ import annotations

import hashlib
from typing import Any

from curl_cffi import requests as cf_requests

from backend.cache import ttl_cache
from backend.config import FMP_API_KEY, TTL_INSIDERS

_LATEST_URL = "https://financialmodelingprep.com/stable/insider-trading/latest"
_SESSION = cf_requests.Session(impersonate="chrome")

_MISSING_KEY = "Add FMP_API_KEY to your .env and restart the API."
_UNAVAILABLE = "Financial Modeling Prep is unavailable. Try again in a few minutes."
_REJECTED = "Financial Modeling Prep rejected the insider-trading request."
_UNEXPECTED = "Financial Modeling Prep returned an unexpected response."


class InsiderTradingError(Exception):
    """Client-safe failure. The message is shown in the UI."""


def _side(transaction_type: Any) -> str | None:
    text = str(transaction_type or "").strip().lower()
    if text.startswith("p-purchase"):
        return "buy"
    if text.startswith("s-sale"):
        return "sell"
    return None


def _number(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value != value:  # NaN
        return None
    return value


def _date_only(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()[:10]
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        return text
    return None


def _filing_url(row: dict) -> str | None:
    for key in ("url", "link", "filingUrl"):
        value = row.get(key)
        if isinstance(value, str) and value.startswith("https://"):
            return value
    return None


def _trade_id(symbol: str, name: str, transaction_date: str | None, shares: float, price: float | None) -> str:
    key = "|".join([symbol, name, transaction_date or "", f"{shares}", "" if price is None else f"{price}"])
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def normalize_trades(rows: list[dict]) -> list[dict]:
    """Keep purchases and sales. Awards, gifts, and other Form 4 codes are dropped."""
    trades: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        side = _side(row.get("transactionType"))
        symbol = str(row.get("symbol") or "").strip().upper()
        shares = _number(row.get("securitiesTransacted"))
        if side is None or not symbol or shares is None or shares <= 0:
            continue
        price = _number(row.get("price"))
        if price is not None and price <= 0:
            price = None
        value = round(shares * price, 2) if price is not None else None
        name = str(row.get("reportingName") or "").strip() or "Unknown insider"
        transaction_date = _date_only(row.get("transactionDate"))
        trades.append(
            {
                "id": _trade_id(symbol, name, transaction_date, shares, price),
                "symbol": symbol,
                "reporting_name": name,
                "owner_type": (str(row.get("typeOfOwner")).strip() or None) if row.get("typeOfOwner") else None,
                "side": side,
                "shares": shares,
                "price": round(price, 4) if price is not None else None,
                "value": value,
                "transaction_date": transaction_date,
                "filing_date": _date_only(row.get("filingDate")),
                "filing_url": _filing_url(row),
                "security_name": (str(row.get("securityName")).strip() or None) if row.get("securityName") else None,
            }
        )
    return trades


def rollup_trades(trades: list[dict]) -> tuple[list[dict], list[dict]]:
    """Group already-normalized trades into bought and sold stock rows."""
    return _rollup_side(trades, "buy"), _rollup_side(trades, "sell")


def _rollup_side(trades: list[dict], side: str) -> list[dict]:
    grouped: dict[str, dict] = {}
    for trade in trades:
        if trade.get("side") != side:
            continue
        symbol = trade["symbol"]
        row = grouped.get(symbol)
        if row is None:
            row = {
                "symbol": symbol,
                "trade_count": 0,
                "shares": 0.0,
                "value": None,
                "latest_transaction_date": None,
            }
            grouped[symbol] = row
        row["trade_count"] += 1
        row["shares"] += float(trade["shares"])
        if trade.get("value") is not None:
            row["value"] = round((row["value"] or 0) + float(trade["value"]), 2)
        traded_on = trade.get("transaction_date")
        if traded_on and (row["latest_transaction_date"] is None or traded_on > row["latest_transaction_date"]):
            row["latest_transaction_date"] = traded_on
    rows = list(grouped.values())
    for row in rows:
        row["shares"] = round(row["shares"], 4)
    rows.sort(key=lambda row: (row["value"] is None, -(row["value"] or 0), -row["shares"], row["symbol"]))
    return rows


def _fetch_raw(page: int, limit: int) -> list[dict]:
    try:
        response = _SESSION.get(
            _LATEST_URL,
            params={"page": page, "limit": limit, "apikey": FMP_API_KEY},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception:
        raise InsiderTradingError(_UNAVAILABLE) from None
    if isinstance(payload, dict):
        raise InsiderTradingError(_REJECTED)
    if not isinstance(payload, list):
        raise InsiderTradingError(_UNEXPECTED)
    return [row for row in payload if isinstance(row, dict)]


def get_latest(page: int, limit: int) -> dict:
    if not FMP_API_KEY:
        raise InsiderTradingError(_MISSING_KEY)
    return _get_latest_cached(page, limit)


@ttl_cache(TTL_INSIDERS)
def _get_latest_cached(page: int, limit: int) -> dict:
    raw = _fetch_raw(page, limit)
    trades = normalize_trades(raw)
    bought, sold = rollup_trades(trades)
    return {
        "page": page,
        "limit": limit,
        "has_more": len(raw) >= limit,
        "trades": trades,
        "bought": bought,
        "sold": sold,
    }
