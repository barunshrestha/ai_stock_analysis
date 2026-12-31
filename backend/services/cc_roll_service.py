"""Covered-call roll analyzer (issue #47).

Compares holding, closing, and rolling one open covered call. Analysis only: nothing
here places an order. Roll filters are separate from the screener's filters.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, fields
from datetime import UTC, date, datetime

import pandas as pd

from backend.services import cc_roll_events, cc_scan_service, options_chain_service, stock_service
from backend.services import cc_roll_math as m
from backend.services.cc_roll_events import RollEvents

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "Quotes are delayed Yahoo Finance data. Delta is a model estimate. A roll credit is not "
    "guaranteed profit, and annualized figures are estimates, not expected returns. "
    "This tool never places orders. Not financial or tax advice."
)

DEFENSIVE = "defensive"
INCOME = "income"
GOAL_SCORING = {"keep_shares": DEFENSIVE, "maximize_income": INCOME, "willing_to_sell": INCOME}

ROLL_OUT = "roll_out"
ROLL_UP_OUT = "roll_up_out"
ROLL_UP = "roll_up"
ROLL_DOWN_OUT = "roll_down_out"

EARNINGS_EXCLUDE = "exclude"
EARNINGS_WARN = "warn"

EVENT_PENALTY = 10.0
MAX_RESULTS = 50
MAX_EXPIRATIONS = 24
_EPS = 1e-9
_OCC = re.compile(r"^([A-Z0-9.]+?)(\d{6})[CP](\d{8})$")

FILTER_LABELS = {
    "nonstandard": "Standard contracts only",
    "quote": "Valid bid and ask",
    "cost_basis": "Strike at or above cost basis",
    "earnings": "Exclude earnings",
    "min_net_credit": "Minimum net credit",
    "max_debit_ratio": "Max debit as % of strike increase",
    "delta_missing": "Delta available",
    "target_delta": "Target delta",
    "min_open_interest": "Minimum open interest",
    "max_spread": "Max bid-ask spread",
    "min_score": "Minimum roll score",
}


@dataclass(frozen=True)
class RollFilters:
    max_days_added: int = 90
    max_dte: int = 120
    min_net_credit: float = 0.0
    max_debit_ratio_pct: float = 0.0
    delta_min: float = 0.15
    delta_max: float = 0.30
    min_open_interest: int = 200
    max_spread_pct: float = 15.0
    earnings_mode: str = EARNINGS_WARN
    min_score: float = 40.0
    allow_roll_down: bool = False
    fee_per_contract: float = 0.65


PRESET_PROFILES: tuple[tuple[str, RollFilters], ...] = (
    ("Conservative", RollFilters(45, 90, 0.10, 0, 0.10, 0.20, 500, 10, EARNINGS_EXCLUDE, 50)),
    ("Balanced", RollFilters()),
    ("Aggressive", RollFilters(180, 210, -1.00, 25, 0.20, 0.40, 100, 20, EARNINGS_WARN, 30)),
)


def filters_from_dict(raw: dict) -> RollFilters:
    """Unknown keys are ignored and missing keys take the Balanced default."""
    defaults = RollFilters()
    values = {}
    for f in fields(RollFilters):
        default = getattr(defaults, f.name)
        value = raw.get(f.name, default)
        values[f.name] = value if isinstance(default, (bool, str)) else type(default)(value)
    return RollFilters(**values)


def filters_to_dict(filters: RollFilters) -> dict:
    return asdict(filters)


def validate_filters(filters: RollFilters) -> None:
    numbers = [v for v in asdict(filters).values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not all(math.isfinite(v) for v in numbers):
        raise ValueError("Filters must be finite numbers.")
    if not 0 <= filters.delta_min <= filters.delta_max <= 1:
        raise ValueError("Delta must be between 0 and 1, with the minimum no higher than the maximum.")
    if not 0 <= filters.max_days_added <= 730 or not 0 <= filters.max_dte <= 730:
        raise ValueError("Day limits must be between 0 and 730.")
    if filters.min_open_interest < 0:
        raise ValueError("Minimum open interest cannot be negative.")
    if filters.max_spread_pct < 0 or filters.max_debit_ratio_pct < 0:
        raise ValueError("Spread and debit limits cannot be negative.")
    if filters.fee_per_contract < 0:
        raise ValueError("Fees cannot be negative.")
    if not 0 <= filters.min_score <= 100:
        raise ValueError("Minimum roll score must be between 0 and 100.")
    if filters.earnings_mode not in (EARNINGS_EXCLUDE, EARNINGS_WARN):
        raise ValueError("Earnings handling must be exclude or warn.")


@dataclass(frozen=True)
class Position:
    symbol: str
    strike: float
    expiration: date
    contracts: int
    premium: float
    open_date: date
    cost_basis: float
    account_type: str = "taxable"
    goal: str = "keep_shares"
    cumulative_premium: float = 0.0  # dollars collected so far, including this call
    roll_count: int = 0


@dataclass(frozen=True)
class Quote:
    strike: float
    expiration: date
    bid: float
    ask: float
    open_interest: int = 0
    delta: float | None = None
    last_trade: date | None = None

    @property
    def mid(self) -> float:
        return m.mid_price(self.bid, self.ask)


def position_from_record(record: dict) -> Position:
    return Position(
        symbol=record["symbol"],
        strike=float(record["strike"]),
        expiration=date.fromisoformat(record["expiration"]),
        contracts=int(record["contracts"]),
        premium=float(record["premium"]),
        open_date=date.fromisoformat(record["open_date"]),
        cost_basis=float(record["cost_basis"]),
        account_type=record["account_type"],
        goal=record["goal"],
        cumulative_premium=float(record["cumulative_premium"]),
        roll_count=int(record["roll_count"]),
    )


# ---------- Quotes ----------


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _trade_date(value) -> date | None:
    if value is None or pd.isna(value):
        return None
    try:
        return pd.Timestamp(value).date()
    except (TypeError, ValueError):
        return None


def is_standard_contract(row, symbol: str) -> bool:
    size = row.get("contractSize")
    if isinstance(size, str) and size.upper() != "REGULAR":
        return False
    contract = row.get("contractSymbol")
    if not isinstance(contract, str) or not contract:
        return True
    match = _OCC.match(contract.upper())
    if not match:
        return False
    return _occ_root(match.group(1)) == _occ_root(symbol)


def _occ_root(symbol: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", symbol.upper())


def _quote(row, expiration: date, spot: float, today: date, *, allow_zero_bid: bool) -> Quote | None:
    strike, bid, ask = _num(row.get("strike")), _num(row.get("bid")), _num(row.get("ask"))
    if strike is None or bid is None or ask is None or strike <= 0:
        return None
    if ask <= 0 or ask < bid or bid < 0 or (bid == 0 and not allow_zero_bid):
        return None
    return Quote(
        strike=strike,
        expiration=expiration,
        bid=bid,
        ask=ask,
        open_interest=int(_num(row.get("openInterest")) or 0),
        delta=cc_scan_service.call_delta(row, spot, (expiration - today).days),
        last_trade=_trade_date(row.get("lastTradeDate")),
    )


def find_current_quote(chain: pd.DataFrame, position: Position, spot: float, today: date) -> Quote | None:
    """Exact strike only. A zero bid is accepted because a nearly worthless call often has none."""
    if chain is None or chain.empty:
        return None
    for _, row in chain.iterrows():
        strike = _num(row.get("strike"))
        if strike is not None and abs(strike - position.strike) < 0.005 and is_standard_contract(row, position.symbol):
            return _quote(row, position.expiration, spot, today, allow_zero_bid=True)
    return None


def is_stale_trade(quote: Quote, today: date) -> bool:
    return quote.last_trade is not None and m.trading_days_between(quote.last_trade, today) > 5


# ---------- Alerts ----------


def _dividend_before(events: RollEvents, expiration: date, today: date) -> bool:
    return events.ex_dividend_date is not None and today <= events.ex_dividend_date <= expiration


def evaluate_alerts(position: Position, quote: Quote | None, spot: float, events: RollEvents, today: date) -> list[dict]:
    """Review triggers that are active now. Triggers that need a quote are skipped without one."""
    alerts: list[dict] = []
    dte = (position.expiration - today).days
    if dte < 0:
        return alerts
    itm = spot > position.strike

    def add(trigger: str, label: str, reason: str) -> None:
        alerts.append({"trigger": trigger, "label": label, "reason": reason})

    if quote is not None:
        captured = m.profit_captured(position.premium, quote.mid)
        if captured >= 0.5 - _EPS:
            add("profit_take", "Profit take",
                f"The call has lost {captured:.0%} of its value (${position.premium:.2f} received, ${quote.mid:.2f} now).")

    original_dte = (position.expiration - position.open_date).days
    if dte <= 21 and original_dte >= 30:
        add("time", "Time", f"{dte} days remain on a call opened with {original_dte}.")

    reasons = []
    if quote is not None and quote.delta is not None and quote.delta >= 0.5 - _EPS:
        reasons.append(f"delta is {quote.delta:.2f}")
    if spot >= position.strike * 0.98 - _EPS:
        reasons.append(f"the stock at ${spot:.2f} is {'above' if itm else 'within 2% of'} the ${position.strike:.2f} strike")
    if reasons:
        text = " and ".join(reasons)
        add("challenged", "Challenged", text[0].upper() + text[1:] + ".")

    if quote is not None:
        extrinsic = m.extrinsic_value(quote.mid, spot, position.strike)
        reasons = []
        if (
            _dividend_before(events, position.expiration, today)
            and events.dividend_amount
            and m.trading_days_between(today, events.ex_dividend_date) <= 5
            and extrinsic < events.dividend_amount
        ):
            label = "estimated ex-dividend" if events.ex_dividend_estimated else "ex-dividend"
            reasons.append(
                f"Extrinsic value ${extrinsic:.2f} is below the ${events.dividend_amount:.2f} dividend "
                f"({label} date {events.ex_dividend_date.isoformat()})."
            )
        if itm and extrinsic < 0.10:
            reasons.append(f"The call is in the money with only ${extrinsic:.2f} of extrinsic value.")
        if reasons:
            add("early_assignment", "Early assignment", " ".join(reasons))

    if dte <= 5 and itm:
        add("near_expiration", "Near expiration", f"The call is in the money with {dte} days left.")
    return alerts


# ---------- Candidates ----------


def classify_roll(old_strike: float, old_exp: date, new_strike: float, new_exp: date) -> str | None:
    gain = new_strike - old_strike
    if new_exp > old_exp:
        if abs(gain) < _EPS:
            return ROLL_OUT
        return ROLL_UP_OUT if gain > 0 else ROLL_DOWN_OUT
    if new_exp == old_exp and gain > _EPS:
        return ROLL_UP
    return None


def expiration_in_window(expiration: date, position: Position, filters: RollFilters, today: date) -> bool:
    if expiration < position.expiration or expiration < today:
        return False
    return (
        (expiration - today).days <= filters.max_dte
        and m.days_added(expiration, position.expiration, today) <= filters.max_days_added
    )


def scale(value: float, zero: float, full: float) -> float:
    """Linear 0–1 between fixed bounds. Works in either direction."""
    return min(max((value - zero) / (full - zero), 0.0), 1.0)


def score_roll(
    *,
    mode: str,
    spot: float,
    contracts: int,
    added_value: float,
    extrinsic_gain: float,
    net_mid: float,
    old_delta: float | None,
    new_delta: float,
    added_days: int,
    new_dte: int,
    open_interest: int,
    spread: float,
    filters: RollFilters,
    earnings: bool,
    ex_dividend: bool,
) -> tuple[float, list[dict]]:
    """Score 0–100 on fixed ranges so results stay comparable across analyses."""
    # Same-expiration rolls add no days, so per-day parts use the time left on the call.
    per_days = added_days if added_days > 0 else max(new_dte, 1)
    credit = scale(net_mid / spot * 100, -1, 2)
    oi_part = scale(math.log10(max(open_interest, 1)), math.log10(100), math.log10(5000))
    liquidity = 0.5 * oi_part + 0.5 * scale(spread, 25, 2)

    if mode == DEFENSIVE:
        value_rate = added_value / m.shares_covered(contracts) / per_days / spot * 100
        reduction = (old_delta - new_delta) if old_delta is not None else 0.0
        parts = [
            ("Added value per day", 35, scale(value_rate, 0, 0.10)),
            ("Delta reduction", 25, scale(reduction, 0, 0.40)),
            ("Net credit", 15, credit),
        ]
    else:
        gain_rate = extrinsic_gain / per_days / spot * 100
        center = (filters.delta_min + filters.delta_max) / 2
        parts = [
            ("Extrinsic gain per day", 35, scale(gain_rate, 0, 0.08)),
            ("Net credit", 20, credit),
            ("Closeness to target delta", 20, scale(abs(new_delta - center), 0.15, 0)),
        ]
    parts += [("Liquidity", 15, liquidity), ("Fewer days added", 10, scale(added_days, 180, 0))]

    breakdown = [{"label": label, "points": round(weight * part, 2), "max": weight} for label, weight, part in parts]
    total = sum(weight * part for _, weight, part in parts)
    for active, label in ((earnings, "Earnings before expiration"), (ex_dividend, "Ex-dividend risk")):
        if active:
            breakdown.append({"label": label, "points": -EVENT_PENALTY, "max": 0})
            total -= EVENT_PENALTY
    return round(min(max(total, 0.0), 100.0), 1), breakdown


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits) + 0.0


def evaluate_candidate(
    position: Position,
    old: Quote,
    new: Quote,
    spot: float,
    events: RollEvents,
    filters: RollFilters,
    mode: str,
    today: date,
    allow_below_cost_basis: bool = False,
) -> tuple[dict | None, str | None]:
    """Return (candidate, None) or (None, key of the first failed filter)."""
    roll_type = classify_roll(position.strike, position.expiration, new.strike, new.expiration)
    if roll_type is None or (roll_type == ROLL_DOWN_OUT and not filters.allow_roll_down):
        return None, None
    if not allow_below_cost_basis and new.strike < position.cost_basis - _EPS:
        return None, "cost_basis"

    earnings = events.earnings_date is not None and today <= events.earnings_date <= new.expiration
    if earnings and filters.earnings_mode == EARNINGS_EXCLUDE:
        return None, "earnings"

    net = m.net_roll_mid(new.mid, old.mid)
    if net < filters.min_net_credit - _EPS:
        return None, "min_net_credit"
    gain = m.strike_gain(new.strike, position.strike)
    ratio = m.debit_ratio(net, gain)
    if net < -_EPS and (ratio is None or ratio * 100 > filters.max_debit_ratio_pct + _EPS):
        return None, "max_debit_ratio"

    if new.delta is None:
        return None, "delta_missing"
    if mode == INCOME and not filters.delta_min - _EPS <= new.delta <= filters.delta_max + _EPS:
        return None, "target_delta"
    if new.open_interest < filters.min_open_interest:
        return None, "min_open_interest"
    spread = m.spread_pct(new.bid, new.ask)
    if spread > filters.max_spread_pct + _EPS:
        return None, "max_spread"

    n = position.contracts
    fees = m.roll_fees(filters.fee_per_contract, n)
    added_days = m.days_added(new.expiration, position.expiration, today)
    new_dte = (new.expiration - today).days
    added_value = m.added_value_if_assigned(gain, net, n, fees)
    new_extrinsic = m.extrinsic_value(new.mid, spot, new.strike)
    ext_gain = m.extrinsic_gain(new_extrinsic, m.extrinsic_value(old.mid, spot, position.strike))
    div_before = _dividend_before(events, new.expiration, today)
    div_risk = div_before and bool(events.dividend_amount) and new_extrinsic < events.dividend_amount

    score, breakdown = score_roll(
        mode=mode, spot=spot, contracts=n, added_value=added_value, extrinsic_gain=ext_gain,
        net_mid=net, old_delta=old.delta, new_delta=new.delta, added_days=added_days,
        new_dte=new_dte, open_interest=new.open_interest, spread=spread, filters=filters,
        earnings=earnings, ex_dividend=div_risk,
    )
    if score < filters.min_score:
        return None, "min_score"

    worst = m.net_roll_worst(new.bid, old.ask)
    net_total = m.net_roll_after_fees(net, n, fees)
    cumulative = position.cumulative_premium + net_total
    annualized = m.annualized_added_value(added_value, position.strike, n, added_days)
    return {
        "id": f"{new.expiration.isoformat()}_{new.strike:g}",
        "roll_type": roll_type,
        "expiration": new.expiration.isoformat(),
        "strike": _r(new.strike),
        "dte": new_dte,
        "days_added": added_days,
        "strike_gain": _r(gain),
        "bid": _r(new.bid),
        "ask": _r(new.ask),
        "mid": _r(new.mid, 3),
        "delta": _r(new.delta, 3),
        "open_interest": new.open_interest,
        "spread_pct": _r(spread),
        "net_mid": _r(net, 3),
        "net_worst": _r(worst, 3),
        "fees": _r(fees),
        "net_after_fees": _r(net_total),
        "debit_ratio_pct": _r(ratio * 100 if ratio is not None else None),
        "realized_pnl": _r(m.realized_pnl(position.premium, old.mid, n)),
        "added_value": _r(added_value),
        "annualized_added_value_pct": _r(annualized * 100 if annualized is not None else None),
        "extrinsic_gain": _r(ext_gain, 3),
        "cumulative_premium": _r(cumulative),
        "adjusted_breakeven": _r(m.adjusted_breakeven(position.cost_basis, cumulative, n)),
        "total_pnl_if_assigned": _r(m.total_pnl_if_assigned(new.strike, position.cost_basis, n, cumulative)),
        "earnings_before_expiration": earnings,
        "ex_dividend_before_expiration": div_before,
        "ex_dividend_risk": div_risk,
        "in_the_money": spot > new.strike,
        "below_cost_basis": new.strike < position.cost_basis - _EPS,
        "stale": is_stale_trade(new, today),
        "score": score,
        "score_breakdown": breakdown,
        "highlights": [],
    }, None


def mark_highlights(candidates: list[dict]) -> dict:
    """Tag the best credit, highest strike for a credit, and shortest roll. Input is sorted by score."""
    highlights: dict[str, str | None] = {"best_credit": None, "highest_strike_credit": None, "shortest": None}
    if not candidates:
        return highlights
    credits = [c for c in candidates if c["net_mid"] > 0]
    picks = {"shortest": min(candidates, key=lambda c: (c["days_added"], -c["score"]))}
    if credits:
        picks["best_credit"] = max(credits, key=lambda c: (c["net_mid"], c["score"]))
        picks["highest_strike_credit"] = max(credits, key=lambda c: (c["strike"], c["score"]))
    for key, pick in picks.items():
        pick["highlights"].append(key)
        highlights[key] = pick["id"]
    return highlights


def build_warnings(position: Position, events: RollEvents) -> list[str]:
    warnings = []
    if position.account_type == "ira":
        warnings.append("IRA: gains and losses inside the account are generally not taxed now.")
    else:
        warnings.append(
            "Taxable account: closing this call realizes a gain or loss, and deep in-the-money calls "
            "may not be qualified covered calls. This is not tax advice."
        )
    if position.roll_count >= 3:
        warnings.append(f"This position has already been rolled {position.roll_count} times.")
    if events.earnings_date and events.earnings_estimated:
        warnings.append(f"The earnings date {events.earnings_date.isoformat()} is estimated.")
    if events.ex_dividend_date and events.ex_dividend_estimated:
        warnings.append(f"The ex-dividend date {events.ex_dividend_date.isoformat()} is estimated from past payments.")
    if events.unavailable:
        warnings.append("Earnings and dividend dates could not be loaded. Check them yourself.")
    warnings.append("A roll realizes the gain or loss on the current call. It does not erase a loss.")
    return warnings


def _current_summary(position: Position, quote: Quote, spot: float, today: date) -> dict:
    n = position.contracts
    return {
        "spot": _r(spot),
        "bid": _r(quote.bid),
        "ask": _r(quote.ask),
        "mid": _r(quote.mid, 3),
        "delta": _r(quote.delta, 3),
        "dte": (position.expiration - today).days,
        "in_the_money": spot > position.strike,
        "intrinsic": _r(m.intrinsic_value(spot, position.strike), 3),
        "extrinsic": _r(m.extrinsic_value(quote.mid, spot, position.strike), 3),
        "profit_captured_pct": _r(m.profit_captured(position.premium, quote.mid) * 100),
        "unrealized_pnl": _r(m.realized_pnl(position.premium, quote.mid, n)),
        "open_interest": quote.open_interest,
        "stale": is_stale_trade(quote, today),
        "cumulative_premium": _r(position.cumulative_premium),
        "adjusted_breakeven": _r(m.adjusted_breakeven(position.cost_basis, position.cumulative_premium, n)),
    }


def _alternatives(position: Position, quote: Quote, spot: float, filters: RollFilters, best: dict | None) -> dict:
    n = position.contracts
    covered = m.shares_covered(n)
    close_fee = filters.fee_per_contract * n
    after_close = position.cumulative_premium - quote.mid * covered - close_fee
    return {
        "hold": {
            "in_the_money": spot > position.strike,
            "premium_kept": _r(position.cumulative_premium),
            "pnl_if_assigned": _r(m.total_pnl_if_assigned(position.strike, position.cost_basis, n, position.cumulative_premium)),
        },
        "close": {
            "cost_mid": _r(quote.mid * covered + close_fee),
            "cost_ask": _r(quote.ask * covered + close_fee),
            "fees": _r(close_fee),
            "realized_pnl": _r(m.realized_pnl(position.premium, quote.mid, n)),
            "cumulative_premium": _r(after_close),
        },
        "roll": best,
    }


def analyze_chains(
    position: Position,
    spot: float,
    chains: dict[date, pd.DataFrame],
    events: RollEvents,
    filters: RollFilters,
    today: date,
    *,
    mode: str | None = None,
    allow_below_cost_basis: bool = False,
) -> dict:
    """Pure analysis over already-loaded chains."""
    mode = mode or GOAL_SCORING.get(position.goal, DEFENSIVE)
    old = find_current_quote(chains.get(position.expiration), position, spot, today)
    if old is None:
        raise LookupError(
            f"No usable quote for the {position.symbol} ${position.strike:g} call expiring "
            f"{position.expiration.isoformat()}. Quotes are often empty outside market hours."
        )

    rejected: Counter[str] = Counter()
    candidates: list[dict] = []
    for expiration, chain in chains.items():
        if chain is None or chain.empty or not expiration_in_window(expiration, position, filters, today):
            continue
        for _, row in chain.iterrows():
            strike = _num(row.get("strike"))
            if strike is None or strike <= 0:
                continue
            roll_type = classify_roll(position.strike, position.expiration, strike, expiration)
            if roll_type is None or (roll_type == ROLL_DOWN_OUT and not filters.allow_roll_down):
                continue
            if not is_standard_contract(row, position.symbol):
                rejected["nonstandard"] += 1
                continue
            new = _quote(row, expiration, spot, today, allow_zero_bid=False)
            if new is None:
                rejected["quote"] += 1
                continue
            candidate, failed = evaluate_candidate(
                position, old, new, spot, events, filters, mode, today, allow_below_cost_basis
            )
            if candidate:
                candidates.append(candidate)
            elif failed:
                rejected[failed] += 1

    candidates.sort(key=lambda c: (-c["score"], c["expiration"], c["strike"]))
    highlights = mark_highlights(candidates)
    shown = candidates[:MAX_RESULTS] + [c for c in candidates[MAX_RESULTS:] if c["highlights"]]
    rejections = [{"filter": k, "label": FILTER_LABELS[k], "count": v} for k, v in rejected.most_common()]

    empty_message = None
    if not candidates:
        # Far strikes with no quote are noise, so name an adjustable filter when there is one.
        fixed = {"quote", "nonstandard", "delta_missing"}
        top = next((r for r in rejections if r["filter"] not in fixed), rejections[0] if rejections else None)
        cause = (
            f"The filter that removed the most candidates was \"{top['label']}\" ({top['count']})."
            if top
            else "No eligible contracts fall inside the day limits."
        )
        empty_message = f"No rolls pass these filters. {cause} Consider assignment or closing instead of forcing a roll."

    return {
        "scoring_mode": mode,
        "current": _current_summary(position, old, spot, today),
        "alerts": evaluate_alerts(position, old, spot, events, today),
        "alternatives": _alternatives(position, old, spot, filters, candidates[0] if candidates else None),
        "candidates": shown,
        "total_matches": len(candidates),
        "highlights": highlights,
        "rejections": rejections,
        "empty_message": empty_message,
        "events": events.to_dict(),
        "warnings": build_warnings(position, events),
        "order_guidance": "If you roll, use one combined limit order starting near the mid price.",
        "filters": filters_to_dict(filters),
        "disclaimer": DISCLAIMER,
    }


# ---------- Market data ----------


def _load_spot(symbol: str) -> tuple[float, date | None]:
    hist = stock_service.get_history(symbol, "5d")
    if hist is None or hist.empty:
        raise LookupError(f"No market data for '{symbol}'.")
    closes = hist["Close"].dropna()
    if closes.empty or float(closes.iloc[-1]) <= 0:
        raise LookupError(f"No market data for '{symbol}'.")
    last = closes.index[-1]
    return float(closes.iloc[-1]), (last.date() if isinstance(last, (datetime, pd.Timestamp)) else None)


def _listed_expirations(symbol: str) -> dict[date, str]:
    listed = {}
    for raw in options_chain_service.get_expirations(symbol):
        parsed = options_chain_service._parse_expiration(raw)
        if parsed:
            listed[parsed] = raw
    return listed


def _load_chain(symbol: str, raw: str) -> pd.DataFrame | None:
    try:
        return options_chain_service.get_calls_chain_cached(symbol, raw)
    except Exception as exc:
        logger.warning("Call chain %s %s failed: %s", symbol, raw, exc)
        return None


def _check_analyzable(position: Position, today: date) -> None:
    if position.expiration < today:
        raise ValueError("This call has expired. Close it in the journal.")
    if position.premium <= 0:
        raise ValueError("The journal trade needs a premium received greater than zero.")


def analyze(
    position: Position,
    filters: RollFilters,
    *,
    mode: str | None = None,
    allow_below_cost_basis: bool = False,
    today: date | None = None,
) -> dict:
    validate_filters(filters)
    today = today or date.today()
    _check_analyzable(position, today)
    spot, spot_date = _load_spot(position.symbol)
    listed = _listed_expirations(position.symbol)
    if position.expiration not in listed:
        raise LookupError(f"Yahoo lists no {position.symbol} options expiring {position.expiration.isoformat()}.")

    window = sorted(e for e in listed if e != position.expiration and expiration_in_window(e, position, filters, today))
    wanted = [position.expiration, *window[:MAX_EXPIRATIONS]]
    with ThreadPoolExecutor(max_workers=4) as pool:
        loaded = list(pool.map(lambda e: _load_chain(position.symbol, listed[e]), wanted))
    if loaded[0] is None:
        raise LookupError("Could not load the option chain for the current call. Try again shortly.")
    chains = {e: c for e, c in zip(wanted, loaded) if c is not None}

    events = cc_roll_events.get_roll_events(position.symbol, today)
    result = analyze_chains(position, spot, chains, events, filters, today,
                            mode=mode, allow_below_cost_basis=allow_below_cost_basis)
    if spot_date and m.trading_days_between(spot_date, today) > 1:
        result["warnings"].insert(0, f"The stock price is from {spot_date.isoformat()} and may be stale.")
    missing = [e.isoformat() for e in wanted if e not in chains]
    if missing:
        result["warnings"].insert(0, f"Could not load these expirations: {', '.join(missing)}.")
    if len(window) > MAX_EXPIRATIONS:
        result["warnings"].append(f"Only the nearest {MAX_EXPIRATIONS} expirations were checked.")
    result["scanned_at"] = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return result


def review(position: Position, today: date | None = None) -> list[dict]:
    """Active alerts for one position, loading only its own expiration."""
    today = today or date.today()
    if position.expiration < today or position.premium <= 0:
        return []
    spot, _ = _load_spot(position.symbol)
    raw = _listed_expirations(position.symbol).get(position.expiration)
    chain = _load_chain(position.symbol, raw) if raw else None
    quote = find_current_quote(chain, position, spot, today)
    return evaluate_alerts(position, quote, spot, cc_roll_events.get_roll_events(position.symbol, today), today)
