"""Earnings and dividend details for the covered-call roll analyzer."""

from __future__ import annotations

import logging
import statistics
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from backend.cache import ttl_cache
from backend.config import TTL_FUNDAMENTALS, TTL_NEWS_CALENDAR
from backend.services import options_chain_service, stock_service
from yahoo_session import get_ticker, with_retry

logger = logging.getLogger(__name__)

# Common payout cadences in days: monthly, quarterly, semiannual, annual.
_CADENCES = (30, 91, 182, 365)
_CADENCE_TOLERANCE = 0.25


@dataclass(frozen=True)
class RollEvents:
    earnings_date: date | None = None
    earnings_estimated: bool = False
    ex_dividend_date: date | None = None
    ex_dividend_estimated: bool = False
    dividend_amount: float | None = None
    unavailable: bool = False

    def to_dict(self) -> dict:
        return {
            "earnings_date": self.earnings_date.isoformat() if self.earnings_date else None,
            "earnings_estimated": self.earnings_estimated,
            "ex_dividend_date": self.ex_dividend_date.isoformat() if self.ex_dividend_date else None,
            "ex_dividend_estimated": self.ex_dividend_estimated,
            "dividend_amount": self.dividend_amount,
            "unavailable": self.unavailable,
        }


def earnings_is_estimated(info: dict, calendar) -> bool:
    """Treat a date as estimated unless Yahoo confirms it."""
    start = options_chain_service._parse_event_date(info.get("earningsTimestampStart"))
    end = options_chain_service._parse_event_date(info.get("earningsTimestampEnd"))
    if start and end and start != end:
        return True
    if len(set(options_chain_service._dates_from_calendar(calendar, "Earnings Date"))) > 1:
        return True
    flag = info.get("isEarningsDateEstimate")
    return True if flag is None else bool(flag)


def declared_ex_dividend(info: dict, calendar, today: date) -> date | None:
    """Next published ex-dividend date. Yahoo stores it as UTC midnight."""
    raw = info.get("exDividendDate")
    dates: list[date] = []
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw == raw and raw > 0:
        dates.append(datetime.fromtimestamp(raw, UTC).date())
    elif raw is not None:
        dates.extend(options_chain_service._collect_dates(raw))
    if not dates:
        # The calendar value can be shifted a day by local time, so it is only a fallback.
        dates.extend(options_chain_service._dates_from_calendar(calendar, "Ex-Dividend Date"))
    upcoming = [d for d in dates if d >= today]
    return min(upcoming) if upcoming else None


def _cadence(history: list[tuple[date, float]]) -> int | None:
    recent = [d for d, _ in history[-6:]]
    gaps = [(b - a).days for a, b in zip(recent, recent[1:])]
    if len(gaps) < 2:
        return None
    median = statistics.median(gaps)
    for cadence in _CADENCES:
        if abs(median - cadence) <= cadence * _CADENCE_TOLERANCE:
            regular = sum(abs(g - cadence) <= cadence * _CADENCE_TOLERANCE for g in gaps)
            return cadence if regular >= len(gaps) * 0.6 else None
    return None


def project_ex_dividend(history: list[tuple[date, float]], today: date) -> date | None:
    """Estimate the next ex-dividend date from a regular payment history."""
    history = sorted(history)
    cadence = _cadence(history)
    if cadence is None:
        return None
    last = history[-1][0]
    # More than two missed intervals suggests the dividend stopped.
    if (today - last).days > cadence * 2:
        return None
    projected = last + timedelta(days=cadence)
    while projected < today:
        projected += timedelta(days=cadence)
    while projected.weekday() >= 5:
        projected += timedelta(days=1)
    return projected


def dividend_amount(info: dict, history: list[tuple[date, float]]) -> float | None:
    if history:
        amount = sorted(history)[-1][1]
        if amount > 0:
            return round(amount, 4)
    last = info.get("lastDividendValue")
    if isinstance(last, (int, float)) and last > 0:
        return round(float(last), 4)
    return None


def build_events(info: dict, calendar, history: list[tuple[date, float]], today: date) -> RollEvents:
    earnings = options_chain_service.upcoming_earnings_date(info, calendar, today)
    ex_div = declared_ex_dividend(info, calendar, today)
    estimated = False
    if ex_div is None:
        ex_div = project_ex_dividend(history, today)
        estimated = ex_div is not None
    return RollEvents(
        earnings_date=earnings,
        earnings_estimated=earnings_is_estimated(info, calendar) if earnings else False,
        ex_dividend_date=ex_div,
        ex_dividend_estimated=estimated,
        dividend_amount=dividend_amount(info, history) if ex_div else None,
    )


@ttl_cache(TTL_FUNDAMENTALS)
def _dividend_history(symbol: str) -> tuple[tuple[date, float], ...]:
    ticker = get_ticker(symbol)
    series = with_retry(lambda: ticker.dividends, attempts=2)
    if series is None or len(series) == 0:
        return ()
    return tuple((idx.date(), float(value)) for idx, value in series.tail(8).items())


@ttl_cache(TTL_NEWS_CALENDAR)
def _load(symbol: str, today: date) -> RollEvents:
    info = stock_service.get_info(symbol) or {}
    try:
        ticker = get_ticker(symbol)
        calendar = with_retry(lambda: ticker.calendar, attempts=2)
    except Exception:
        calendar = None
    try:
        history = list(_dividend_history(symbol))
    except Exception as exc:
        logger.warning("Dividend history unavailable for %s: %s", symbol, exc)
        history = []
    return build_events(info, calendar, history, today)


def get_roll_events(symbol: str, today: date) -> RollEvents:
    try:
        return _load(symbol.upper(), today)
    except Exception as exc:
        logger.warning("Events unavailable for %s: %s", symbol, exc)
        return RollEvents(unavailable=True)
