"""Earnings dates for the cash-secured put roll analyzer."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta

from backend.cache import ttl_cache
from backend.config import TTL_NEWS_CALENDAR
from backend.services import cc_roll_events, options_chain_service, stock_service
from yahoo_session import get_ticker, with_retry

logger = logging.getLogger(__name__)

KNOWN = "known"
NOT_APPLICABLE = "not_applicable"
UNKNOWN = "unknown"

_NO_EARNINGS_TYPES = {"ETF", "MUTUALFUND", "INDEX", "FUTURE", "CURRENCY", "CRYPTOCURRENCY"}
_EARNINGS_KEYS = ("earningsTimestampStart", "earningsTimestampEnd", "earningsTimestamp", "earningsDate")
_QUARTER_DAYS = 91


@dataclass(frozen=True)
class Earnings:
    date: date | None = None
    estimated: bool = False
    status: str = UNKNOWN

    def before(self, expiration: date, today: date) -> bool:
        return self.date is not None and today <= self.date <= expiration

    def to_dict(self) -> dict:
        return {
            "earnings_date": self.date.isoformat() if self.date else None,
            "earnings_estimated": self.estimated,
            "earnings_status": self.status,
        }


def build_earnings(info: dict, calendar, today: date) -> Earnings:
    if str(info.get("quoteType") or "").upper() in _NO_EARNINGS_TYPES:
        return Earnings(status=NOT_APPLICABLE)
    upcoming = options_chain_service.upcoming_earnings_date(info, calendar, today)
    if upcoming:
        return Earnings(upcoming, cc_roll_events.earnings_is_estimated(info, calendar), KNOWN)

    past = options_chain_service._dates_from_calendar(calendar, "Earnings Date")
    for key in _EARNINGS_KEYS:
        past.extend(options_chain_service._collect_dates(info.get(key)))
    if not past:
        return Earnings()
    projected = max(past)
    while projected < today:
        projected += timedelta(days=_QUARTER_DAYS)
    return Earnings(projected, True, KNOWN)


@ttl_cache(TTL_NEWS_CALENDAR)
def _load(symbol: str, today: date) -> Earnings:
    info = stock_service.get_info(symbol) or {}
    if str(info.get("quoteType") or "").upper() in _NO_EARNINGS_TYPES:
        return Earnings(status=NOT_APPLICABLE)
    try:
        ticker = get_ticker(symbol)
        calendar = with_retry(lambda: ticker.calendar, attempts=2)
    except Exception:
        calendar = None
    return build_earnings(info, calendar, today)


def get_earnings(symbol: str, today: date) -> Earnings:
    try:
        return _load(symbol.upper(), today)
    except Exception as exc:
        logger.warning("Earnings unavailable for %s: %s", symbol, exc)
        return Earnings()
