"""Cash-secured put roll analyzer (issue #48).

Compares holding, closing, assignment, and rolling one open short put. Analysis only:
nothing here places an order.
"""

from __future__ import annotations

import logging
import math
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, fields
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import pandas as pd

from backend.config import CSP_RISK_FREE_RATE
from backend.services import cc_scan_service, csp_roll_events, csp_scan_service, options_chain_service
from backend.services import csp_roll_math as m
from backend.services.cc_roll_service import (
    Quote,
    _listed_expirations,
    _load_spot,
    _num,
    _r,
    is_standard_contract,
    scale,
)
from backend.services.csp_roll_events import Earnings

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "Quotes are delayed Yahoo Finance data. Delta is a model estimate. A roll credit is not "
    "guaranteed profit, and annualized figures are estimates, not expected returns. "
    "This tool never places orders. Not financial or tax advice."
)

DEFENSIVE = "defensive"
INCOME = "income"

ROLL_OUT = "roll_out"
ROLL_DOWN_OUT = "roll_down_out"
ROLL_DOWN = "roll_down"
ROLL_UP_OUT = "roll_up_out"

EARNINGS_EXCLUDE = "exclude"
EARNINGS_WARN = "warn"

PENALTY = 10.0
MAX_DEBIT_RATIO = 0.25
MAX_RESULTS = 50
MAX_EXPIRATIONS = 24
STALE_MINUTES = 15
DEFAULT_RATE_PCT = round(CSP_RISK_FREE_RATE * 100, 4)
_EPS = 1e-9
_MARKET_TZ = ZoneInfo("America/New_York")

RULE_LABELS = {
    "nonstandard": "Standard contracts only",
    "quote": "Valid bid and ask",
    "earnings": "Exclude earnings",
    "min_open_interest": "Minimum open interest",
    "max_spread": "Max bid-ask spread",
    "scanner": "CSP scanner profile",
    "below_spot": "Strike below the stock price",
    "delta_missing": "Delta available",
    "delta_decrease": "Delta must decrease",
    "min_net_credit": "Minimum net credit after fees",
    "debit_limit": "Debit at most 25% of the strike drop",
    "extrinsic_gain": "Must add extrinsic value",
    "min_annualized": "Minimum annualized extrinsic gain",
    "cash": "Enough cash in this account",
    "max_price": "Effective cost within maximum purchase price",
    "min_score": "Minimum roll score",
}


@dataclass(frozen=True)
class RollFilters:
    min_net_credit: float = 0.10
    max_days_added: int = 60
    max_dte: int = 90
    min_annualized_pct: float = 8.0
    min_open_interest: int = 300
    max_spread_pct: float = 15.0
    earnings_mode: str = EARNINGS_EXCLUDE
    max_defensive_rolls: int = 2
    max_concentration_pct: float = 20.0
    min_score: float = 40.0
    allow_roll_up: bool = False
    allow_debit: bool = False
    fee_per_contract: float = 0.65
    risk_free_rate_pct: float = DEFAULT_RATE_PCT


PRESET_PROFILES: tuple[tuple[str, RollFilters], ...] = (
    ("Conservative", RollFilters(0.20, 45, 60, 10.0, 500, 10.0, EARNINGS_EXCLUDE, 1, 10.0, 50.0)),
    ("Balanced", RollFilters()),
    ("Aggressive", RollFilters(0.05, 90, 120, 6.0, 100, 20.0, EARNINGS_WARN, 3, 30.0, 30.0)),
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
    if any(v < 0 for v in numbers):
        raise ValueError("Filters cannot be negative.")
    if filters.max_days_added > 730 or filters.max_dte > 730:
        raise ValueError("Day limits must be between 0 and 730.")
    if filters.min_score > 100:
        raise ValueError("Minimum roll score must be between 0 and 100.")
    if filters.max_concentration_pct > 100:
        raise ValueError("Max share of account must be between 0 and 100%.")
    if filters.risk_free_rate_pct > 25:
        raise ValueError("Risk-free rate must be between 0 and 25%.")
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
    cash_available: float = 0.0
    wants_to_own: bool = True
    max_purchase_price: float | None = None
    account_type: str = "taxable"
    account_value: float | None = None
    cumulative_premium: float = 0.0  # dollars collected so far, including this put
    roll_count: int = 0
    defensive_roll_count: int = 0
    other_collateral: float = 0.0  # other open linked puts in this account
    other_symbol_collateral: float = 0.0  # the part of that on this symbol

    @property
    def collateral(self) -> float:
        return m.cash_secured(self.strike, self.contracts)

    @property
    def effective_cost(self) -> float:
        return m.effective_cost(self.strike, self.cumulative_premium, self.contracts)

    @property
    def account_size(self) -> float:
        if self.account_value:
            return self.account_value
        return self.cash_available + self.collateral + self.other_collateral


def position_from_record(record: dict) -> Position:
    values = {f.name: record[f.name] for f in fields(Position)}
    values["expiration"] = date.fromisoformat(values["expiration"])
    values["open_date"] = date.fromisoformat(values["open_date"])
    return Position(**values)


# ---------- Quotes ----------


def _quote(row, expiration: date, spot: float, today: date, rate: float, *, allow_zero_bid: bool) -> Quote | None:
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
        delta=csp_scan_service.put_delta(row, spot, (expiration - today).days, rate),
    )


def find_current_quote(
    chain: pd.DataFrame | None, position: Position, spot: float, today: date, rate: float = CSP_RISK_FREE_RATE
) -> Quote | None:
    """Exact strike only. A zero bid is accepted because a nearly worthless put often has none."""
    if chain is None or chain.empty:
        return None
    for _, row in chain.iterrows():
        strike = _num(row.get("strike"))
        if strike is not None and abs(strike - position.strike) < 0.005 and is_standard_contract(row, position.symbol):
            return _quote(row, position.expiration, spot, today, rate, allow_zero_bid=True)
    return None


# ---------- Conditions and alerts ----------


def is_itm(strike: float, spot: float) -> bool:
    return spot < strike


def _challenge_reasons(position: Position, quote: Quote | None, spot: float) -> list[str]:
    reasons = []
    if quote is not None and quote.delta is not None and quote.delta >= 0.45 - _EPS:
        reasons.append(f"delta is {quote.delta:.2f}")
    if spot <= position.strike * 1.02 + _EPS:
        where = "below" if is_itm(position.strike, spot) else "within 2% of"
        reasons.append(f"the stock at ${spot:.2f} is {where} the ${position.strike:.2f} strike")
    return reasons


def is_profit_take(position: Position, quote: Quote) -> bool:
    return m.profit_captured(position.premium, quote.mid) >= 0.5 - _EPS


def is_loss_limit(position: Position, quote: Quote) -> bool:
    return quote.mid - position.premium >= 2 * position.premium - _EPS


def evaluate_alerts(
    position: Position, quote: Quote | None, spot: float, today: date, rate: float = CSP_RISK_FREE_RATE
) -> list[dict]:
    """Review triggers active now, loss limit first. Triggers that need a quote are skipped without one."""
    alerts: list[dict] = []
    dte = (position.expiration - today).days
    if dte < 0:
        return alerts
    itm = is_itm(position.strike, spot)

    def add(trigger: str, label: str, reason: str) -> None:
        alerts.append({"trigger": trigger, "label": label, "reason": reason})

    if quote is not None and is_loss_limit(position, quote):
        multiple = (quote.mid - position.premium) / position.premium
        add("loss_limit", "Loss limit",
            f"The loss is {multiple:.1f}× the premium received (${position.premium:.2f} received, "
            f"${quote.mid:.2f} now). Consider closing first.")
    if quote is not None and is_profit_take(position, quote):
        captured = m.profit_captured(position.premium, quote.mid)
        add("profit_take", "Profit take",
            f"{captured:.0%} of the premium is captured (${position.premium:.2f} received, ${quote.mid:.2f} now).")

    original_dte = (position.expiration - position.open_date).days
    if dte <= 21 and original_dte >= 30:
        add("time", "Time", f"{dte} days remain on a put opened with {original_dte}.")

    reasons = _challenge_reasons(position, quote, spot)
    if reasons:
        text = " and ".join(reasons)
        add("challenged", "Challenged", text[0].upper() + text[1:] + ".")

    if quote is not None and itm:
        extrinsic = m.extrinsic_value(quote.mid, spot, position.strike)
        threshold = max(0.10, m.estimated_carry(position.strike, rate, dte))
        if extrinsic < threshold:
            add("early_assignment", "Early assignment",
                f"The put is in the money with ${extrinsic:.2f} of extrinsic value, below the "
                f"${threshold:.2f} threshold (the greater of $0.10 or interest on the strike).")

    if dte <= 5 and itm:
        add("near_expiration", "Near expiration", f"The put is in the money with {dte} days left.")
    return alerts


def roll_kind(position: Position, quote: Quote, spot: float) -> str | None:
    if _challenge_reasons(position, quote, spot):
        return DEFENSIVE
    return INCOME if is_profit_take(position, quote) else None


def blocking_reason(position: Position, quote: Quote, kind: str | None, filters: RollFilters) -> str | None:
    if kind is None:
        return ("Rolls are offered only when the put is challenged or at least 50% of the premium "
                "is captured. Neither applies now.")
    if kind == INCOME:
        return None
    if not position.wants_to_own:
        return "Defensive rolls are offered only if you still want to own the stock."
    if position.defensive_roll_count >= filters.max_defensive_rolls:
        return (f"The limit of {filters.max_defensive_rolls} defensive "
                f"roll{'' if filters.max_defensive_rolls == 1 else 's'} per chain is reached.")
    if quote.delta is None:
        return "Delta is unavailable for the current put, so a defensive roll cannot be checked."
    return None


# ---------- Candidates ----------


def classify_roll(old_strike: float, old_exp: date, new_strike: float, new_exp: date) -> str | None:
    reduction = m.strike_reduction(old_strike, new_strike)
    if new_exp > old_exp:
        if abs(reduction) < _EPS:
            return ROLL_OUT
        return ROLL_DOWN_OUT if reduction > 0 else ROLL_UP_OUT
    if new_exp == old_exp and reduction > _EPS:
        return ROLL_DOWN
    return None


def _allowed_type(position: Position, strike: float, expiration: date, kind: str, filters: RollFilters) -> str | None:
    roll_type = classify_roll(position.strike, position.expiration, strike, expiration)
    if roll_type == ROLL_UP_OUT and not (kind == INCOME and filters.allow_roll_up):
        return None
    return roll_type


def expiration_in_window(expiration: date, position: Position, filters: RollFilters, today: date) -> bool:
    if expiration < position.expiration or expiration < today:
        return False
    return (
        (expiration - today).days <= filters.max_dte
        and m.days_added(expiration, position.expiration, today) <= filters.max_days_added
    )


def scanner_scores(
    symbol: str, spot: float, chains: dict[date, pd.DataFrame], scan: csp_scan_service.ScanFilters, today: date
) -> dict[tuple[date, float], float]:
    """Composite score of every put the CSP scanner would return for this profile."""
    survivors: list[dict] = []
    for expiration, chain in chains.items():
        survivors.extend(csp_scan_service.candidates_from_chain(
            chain, symbol=symbol, spot=spot, expiration=expiration.isoformat(),
            dte=(expiration - today).days, filters=scan,
        ))
    scored = csp_scan_service.apply_relative_scores(survivors, scan.min_score)
    return {(date.fromisoformat(c["expiration"]), c["strike"]): c["composite_score"] for c in scored}


def score_roll(
    *,
    kind: str,
    new_strike: float,
    contracts: int,
    added_value: float,
    extrinsic_gain: float,
    delta_reduction: float,
    scanner_score: float,
    added_days: int,
    new_dte: int,
    open_interest: int,
    spread: float,
    earnings: bool,
    worst_is_debit: bool,
) -> tuple[float, list[dict]]:
    """Score 0–100 on fixed ranges so results stay comparable across analyses."""
    # Same-expiration rolls add no days, so per-day parts use the time left on the put.
    per_days = added_days if added_days > 0 else max(new_dte, 1)
    oi_part = scale(math.log10(max(open_interest, 1)), math.log10(100), math.log10(5000))
    liquidity = 0.5 * oi_part + 0.5 * scale(spread, 25, 2)

    if kind == DEFENSIVE:
        value_rate = added_value / m.cash_secured(new_strike, contracts) / per_days * 100
        parts = [
            ("Added value per day", 30, scale(value_rate, 0, 0.10)),
            ("Delta reduction", 25, scale(delta_reduction, 0, 0.30)),
            ("Extrinsic gain", 15, scale(extrinsic_gain / new_strike * 100, 0, 2)),
            ("Liquidity", 15, liquidity),
        ]
    else:
        annualized = m.annualized_extrinsic_gain(extrinsic_gain, new_strike, per_days) * 100
        parts = [
            ("Annualized extrinsic gain", 35, scale(annualized, 0, 30)),
            ("Scanner score", 30, scale(scanner_score, 0, 100)),
            ("Liquidity", 20, liquidity),
        ]
    parts.append(("Fewer days added", 15, scale(added_days, 90, 0)))

    breakdown = [{"label": label, "points": round(weight * part, 2), "max": weight} for label, weight, part in parts]
    total = sum(weight * part for _, weight, part in parts)
    for active, label in ((earnings, "Earnings before expiration"), (worst_is_debit, "Worst fill is a debit")):
        if active:
            breakdown.append({"label": label, "points": -PENALTY, "max": 0})
            total -= PENALTY
    return round(min(max(total, 0.0), 100.0), 1), breakdown


def _credit_failure(net_share: float, reduction: float, filters: RollFilters) -> str | None:
    if net_share >= filters.min_net_credit - _EPS:
        return None
    if not filters.allow_debit or net_share >= -_EPS:
        return "min_net_credit"
    ratio = m.debit_ratio(net_share, reduction)
    if ratio is None or ratio > MAX_DEBIT_RATIO + _EPS:
        return "debit_limit"
    return None


def concentration_pct(position: Position, secured: float) -> float:
    size = position.account_size
    return (position.other_symbol_collateral + secured) / size * 100 if size > 0 else 0.0


@dataclass(frozen=True)
class Context:
    position: Position
    old: Quote
    spot: float
    earnings: Earnings
    filters: RollFilters
    kind: str
    today: date
    contracts: int
    scanner: dict[tuple[date, float], float] | None = None


def evaluate_candidate(ctx: Context, new: Quote) -> tuple[dict | None, str | None]:
    """Return (candidate, None) or (None, key of the first failed rule)."""
    p, old, f, spot, n = ctx.position, ctx.old, ctx.filters, ctx.spot, ctx.contracts
    roll_type = _allowed_type(p, new.strike, new.expiration, ctx.kind, f)
    if roll_type is None:
        return None, None

    earnings = ctx.earnings.before(new.expiration, ctx.today)
    if earnings and f.earnings_mode == EARNINGS_EXCLUDE:
        return None, "earnings"
    if new.open_interest < f.min_open_interest:
        return None, "min_open_interest"
    spread = m.spread_pct(new.bid, new.ask)
    if spread > f.max_spread_pct + _EPS:
        return None, "max_spread"

    scanner_score = None
    if ctx.kind == INCOME:
        scanner_score = (ctx.scanner or {}).get((new.expiration, round(new.strike, 2)))
        if scanner_score is None:
            return None, "scanner"
        if new.strike >= spot:
            return None, "below_spot"
    if new.delta is None:
        return None, "delta_missing"
    delta_reduction = (old.delta - new.delta) if old.delta is not None else 0.0
    if ctx.kind == DEFENSIVE and delta_reduction <= _EPS:
        return None, "delta_decrease"

    net = m.net_roll_mid(new.mid, old.mid)
    reduction = m.strike_reduction(p.strike, new.strike)
    net_share = m.net_per_share_after_fees(net, f.fee_per_contract)
    failed = _credit_failure(net_share, reduction, f)
    if failed:
        return None, failed

    ext_gain = m.extrinsic_gain(
        m.extrinsic_value(new.mid, spot, new.strike), m.extrinsic_value(old.mid, spot, p.strike))
    if ext_gain <= _EPS:
        return None, "extrinsic_gain"
    added_days = m.days_added(new.expiration, p.expiration, ctx.today)
    annualized = m.annualized_extrinsic_gain(ext_gain, new.strike, added_days)
    if annualized is not None and annualized * 100 < f.min_annualized_pct - _EPS:
        return None, "min_annualized"

    fees = m.roll_fees(f.fee_per_contract, p.contracts, n)
    net_total = m.net_credit_after_fees(new.mid, old.mid, p.contracts, n, fees)
    secured = m.cash_secured(new.strike, n)
    if secured > m.usable_cash(p.cash_available, p.collateral, net_total) + _EPS:
        return None, "cash"

    cumulative = p.cumulative_premium + net_total
    cost = m.effective_cost(new.strike, cumulative, n)
    if p.max_purchase_price is not None and cost > p.max_purchase_price + _EPS:
        return None, "max_price"

    new_dte = (new.expiration - ctx.today).days
    added_value = m.added_value_if_assigned(reduction, net, n, m.roll_fees(f.fee_per_contract, n, n))
    worst = m.net_roll_worst(new.bid, old.ask)
    score, breakdown = score_roll(
        kind=ctx.kind, new_strike=new.strike, contracts=n, added_value=added_value,
        extrinsic_gain=ext_gain, delta_reduction=delta_reduction, scanner_score=scanner_score or 0.0,
        added_days=added_days, new_dte=new_dte, open_interest=new.open_interest, spread=spread,
        earnings=earnings, worst_is_debit=worst < -_EPS,
    )
    if score < f.min_score:
        return None, "min_score"

    share = concentration_pct(p, secured)
    return {
        "id": f"{new.expiration.isoformat()}_{new.strike:g}",
        "roll_type": roll_type,
        "roll_kind": ctx.kind,
        "expiration": new.expiration.isoformat(),
        "strike": _r(new.strike),
        "contracts": n,
        "dte": new_dte,
        "days_added": added_days,
        "strike_reduction": _r(reduction),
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
        "realized_pnl": _r(m.realized_pnl(p.premium, old.mid, p.contracts)),
        "extrinsic_gain": _r(ext_gain, 3),
        "annualized_extrinsic_gain_pct": _r(annualized * 100 if annualized is not None else None),
        "added_value": _r(added_value),
        "cash_secured": _r(secured),
        "cash_freed": _r(m.cash_freed(p.strike, new.strike, p.contracts, n)),
        "cumulative_premium": _r(cumulative),
        "effective_cost": _r(cost),
        "earnings_date": ctx.earnings.date.isoformat() if ctx.earnings.date else None,
        "earnings_before_expiration": earnings,
        "scanner_score": scanner_score,
        "in_the_money": is_itm(new.strike, spot),
        "concentration_pct": _r(share, 1),
        "over_concentrated": share > f.max_concentration_pct + _EPS,
        # Round like the browser so the suggested price matches the table.
        "limit_price": math.copysign(math.floor(abs(_r(net, 3)) * 100 + 0.5 + _EPS) / 100, net),
        "score": score,
        "score_breakdown": breakdown,
        "highlights": [],
    }, None


def mark_highlights(candidates: list[dict]) -> dict:
    """Tag the best credit, lowest strike for a credit, and shortest roll. Input is sorted by score."""
    highlights: dict[str, str | None] = {"best_credit": None, "lowest_strike_credit": None, "shortest": None}
    if not candidates:
        return highlights
    credits = [c for c in candidates if c["net_mid"] > 0]
    picks = {"shortest": min(candidates, key=lambda c: (c["days_added"], -c["score"]))}
    if credits:
        picks["best_credit"] = max(credits, key=lambda c: (c["net_mid"], c["score"]))
        picks["lowest_strike_credit"] = min(credits, key=lambda c: (c["strike"], -c["score"]))
    for key, pick in picks.items():
        pick["highlights"].append(key)
        highlights[key] = pick["id"]
    return highlights


def build_warnings(position: Position, earnings: Earnings, filters: RollFilters, candidates: list[dict]) -> list[str]:
    warnings = ["Rolling keeps the full downside risk of owning the stock. "
                "A roll realizes the gain or loss on the current put and does not erase a loss."]
    if position.account_type == "taxable":
        warnings.append("Taxable account: closing this put realizes a gain or loss, and wash sale rules "
                        "may apply. This is not tax advice.")
    used, limit = position.defensive_roll_count, filters.max_defensive_rolls
    if used >= limit:
        warnings.append(f"Defensive roll limit reached: {used} of {limit} used in this chain.")
    basis = "the account value" if position.account_value else "the cash in this account"
    share = concentration_pct(position, position.collateral)
    if share > filters.max_concentration_pct + _EPS:
        warnings.append(f"{position.symbol} puts secure {share:.0f}% of {basis}, above your "
                        f"{filters.max_concentration_pct:g}% limit.")
    elif any(c["over_concentrated"] for c in candidates):
        warnings.append(f"Some candidates would put more than {filters.max_concentration_pct:g}% of {basis} "
                        f"into {position.symbol}.")
    if any(c["in_the_money"] for c in candidates):
        warnings.append("Candidates marked \"Still ITM\" leave you in the money after the roll.")
    if earnings.status == csp_roll_events.UNKNOWN:
        warnings.append("No earnings date was found. Check for earnings before the new expiration yourself.")
    elif earnings.estimated:
        warnings.append(f"The earnings date {earnings.date.isoformat()} is estimated.")
    return warnings


def _current_summary(position: Position, quote: Quote, spot: float, today: date) -> dict:
    return {
        "spot": _r(spot),
        "bid": _r(quote.bid),
        "ask": _r(quote.ask),
        "mid": _r(quote.mid, 3),
        "delta": _r(quote.delta, 3),
        "dte": (position.expiration - today).days,
        "in_the_money": is_itm(position.strike, spot),
        "intrinsic": _r(m.intrinsic_value(spot, position.strike), 3),
        "extrinsic": _r(m.extrinsic_value(quote.mid, spot, position.strike), 3),
        "profit_captured_pct": _r(m.profit_captured(position.premium, quote.mid) * 100),
        "unrealized_pnl": _r(m.realized_pnl(position.premium, quote.mid, position.contracts)),
        "open_interest": quote.open_interest,
        "cash_secured": _r(position.collateral),
        "cumulative_premium": _r(position.cumulative_premium),
        "effective_cost": _r(position.effective_cost),
    }


def estimate_covered_call(
    position: Position, spot: float, expiration: date, chain: pd.DataFrame | None, today: date
) -> dict | None:
    """The call nearest 0.30 delta at or above the effective cost and the stock price."""
    if chain is None or chain.empty:
        return None
    floor = max(position.effective_cost, spot)
    dte = (expiration - today).days
    best = None
    for _, row in chain.iterrows():
        strike, bid, ask = _num(row.get("strike")), _num(row.get("bid")), _num(row.get("ask"))
        if strike is None or bid is None or ask is None or strike < floor or bid <= 0 or ask < bid:
            continue
        if not is_standard_contract(row, position.symbol):
            continue
        delta = cc_scan_service.call_delta(row, spot, dte)
        if delta is None:
            continue
        if best is None or abs(delta - 0.30) < abs(best[2] - 0.30):
            best = (strike, m.mid_price(bid, ask), delta)
    if best is None:
        return None
    strike, mid, delta = best
    return {
        "strike": _r(strike),
        "expiration": expiration.isoformat(),
        "dte": dte,
        "delta": _r(delta, 3),
        "mid": _r(mid, 3),
        "premium": _r(mid * m.shares_covered(position.contracts)),
        "effective_cost_after": _r(position.effective_cost - mid),
    }


def _alternatives(position, quote, spot, filters, best, covered_call) -> dict:
    n = position.contracts
    shares = m.shares_covered(n)
    close_fee = filters.fee_per_contract * n
    cost_mid = quote.mid * shares + close_fee
    return {
        "hold": {
            "in_the_money": is_itm(position.strike, spot),
            "premium_kept": _r(position.cumulative_premium),
            "pnl_at_spot": _r(position.cumulative_premium - m.intrinsic_value(spot, position.strike) * shares),
        },
        "close": {
            "cost_mid": _r(cost_mid),
            "cost_ask": _r(quote.ask * shares + close_fee),
            "fees": _r(close_fee),
            "realized_pnl": _r(m.realized_pnl(position.premium, quote.mid, n)),
            "cumulative_premium": _r(position.cumulative_premium - cost_mid),
            "cash_released": _r(position.collateral - cost_mid),
        },
        "assign": {
            "shares": shares,
            "cash_used": _r(position.collateral),
            "effective_cost": _r(position.effective_cost),
            "pnl_at_spot": _r((spot - position.effective_cost) * shares),
            "covered_call": covered_call,
        },
        "roll": best,
    }


def _fallback(position: Position) -> str:
    acceptable = position.max_purchase_price is None or position.effective_cost <= position.max_purchase_price + _EPS
    return "assign" if position.wants_to_own and acceptable else "close"


def _empty_message(position: Position, cause: str, suggestion: str) -> str:
    if suggestion == "assign":
        advice = f"Consider taking assignment at an effective cost of ${position.effective_cost:.2f}."
    else:
        advice = "Consider closing the put."
    return f"No favorable roll. {cause} {advice}"


def _collect(ctx: Context, chains: dict[date, pd.DataFrame]) -> tuple[list[dict], Counter]:
    rejected: Counter[str] = Counter()
    candidates: list[dict] = []
    rate = ctx.filters.risk_free_rate_pct / 100
    for expiration, chain in chains.items():
        if chain is None or chain.empty or not expiration_in_window(expiration, ctx.position, ctx.filters, ctx.today):
            continue
        for _, row in chain.iterrows():
            strike = _num(row.get("strike"))
            if strike is None or strike <= 0:
                continue
            if _allowed_type(ctx.position, strike, expiration, ctx.kind, ctx.filters) is None:
                continue
            if not is_standard_contract(row, ctx.position.symbol):
                rejected["nonstandard"] += 1
                continue
            new = _quote(row, expiration, ctx.spot, ctx.today, rate, allow_zero_bid=False)
            if new is None:
                rejected["quote"] += 1
                continue
            candidate, failed = evaluate_candidate(ctx, new)
            if candidate:
                candidates.append(candidate)
            elif failed:
                rejected[failed] += 1
    return candidates, rejected


def _require_quote(chains, position, spot, today, filters) -> Quote:
    old = find_current_quote(chains.get(position.expiration), position, spot, today, filters.risk_free_rate_pct / 100)
    if old is None:
        raise LookupError(
            f"No usable quote for the {position.symbol} ${position.strike:g} put expiring "
            f"{position.expiration.isoformat()}. Quotes are often empty outside market hours."
        )
    return old


def _check_contracts(position: Position, contracts: int | None) -> int:
    n = position.contracts if contracts is None else contracts
    if not 1 <= n <= position.contracts:
        raise ValueError(f"You can roll into between 1 and {position.contracts} contracts.")
    return n


def analyze_chains(
    position: Position,
    spot: float,
    chains: dict[date, pd.DataFrame],
    earnings: Earnings,
    filters: RollFilters,
    today: date,
    *,
    scan: csp_scan_service.ScanFilters | None = None,
    contracts: int | None = None,
    covered_call: dict | None = None,
) -> dict:
    """Pure analysis over already-loaded chains."""
    n = _check_contracts(position, contracts)
    old = _require_quote(chains, position, spot, today, filters)
    kind = roll_kind(position, old, spot)
    blocked = blocking_reason(position, old, kind, filters)

    candidates: list[dict] = []
    rejected: Counter[str] = Counter()
    if blocked is None:
        scores = None
        if kind == INCOME:
            scores = scanner_scores(position.symbol, spot, chains, scan or csp_scan_service.ScanFilters(), today)
        candidates, rejected = _collect(Context(position, old, spot, earnings, filters, kind, today, n, scores), chains)

    candidates.sort(key=lambda c: (-c["score"], c["strike"], c["expiration"]))
    highlights = mark_highlights(candidates)
    shown = candidates[:MAX_RESULTS] + [c for c in candidates[MAX_RESULTS:] if c["highlights"]]
    rejections = [{"filter": k, "label": RULE_LABELS[k], "count": v} for k, v in rejected.most_common()]

    loss_limit = is_loss_limit(position, old)
    suggestion = "close" if loss_limit else None
    empty_message = None
    if not candidates:
        # Far strikes with no quote are noise, so name a meaningful rule when there is one.
        fixed = {"quote", "nonstandard", "delta_missing"}
        top = next((r for r in rejections if r["filter"] not in fixed), rejections[0] if rejections else None)
        if blocked:
            cause = blocked
        elif top:
            cause = f"The rule that removed the most candidates was \"{top['label']}\" ({top['count']})."
        else:
            cause = "No eligible contracts fall inside the day limits."
        suggestion = suggestion or _fallback(position)
        empty_message = _empty_message(position, cause, suggestion)

    best = candidates[0] if candidates else None
    guidance = "If you roll, use one combined limit order starting near the mid price."
    if best:
        side = "credit" if best["limit_price"] >= 0 else "debit"
        guidance += f" For the top candidate that is about ${abs(best['limit_price']):.2f} {side} per share."
        if n < position.contracts:
            guidance += f" The other {position.contracts - n} would be bought back separately."

    return {
        "roll_kind": kind,
        "contracts": n,
        "current": _current_summary(position, old, spot, today),
        "alerts": evaluate_alerts(position, old, spot, today, filters.risk_free_rate_pct / 100),
        "loss_limit_hit": loss_limit,
        "suggestion": suggestion,
        "alternatives": _alternatives(position, old, spot, filters, best, covered_call),
        "candidates": shown,
        "total_matches": len(candidates),
        "highlights": highlights,
        "rejections": rejections,
        "empty_message": empty_message,
        "earnings": earnings.to_dict(),
        "warnings": build_warnings(position, earnings, filters, candidates),
        "order_guidance": guidance,
        "filters": filters_to_dict(filters),
        "disclaimer": DISCLAIMER,
    }


# ---------- Market data ----------


def market_is_open(now: datetime | None = None) -> bool:
    """Regular US session on weekdays. Holidays are ignored."""
    local = (now or datetime.now(UTC)).astimezone(_MARKET_TZ)
    return local.weekday() < 5 and time(9, 30) <= local.time() < time(16, 0)


def _load_chain(symbol: str, raw: str) -> pd.DataFrame | None:
    try:
        return options_chain_service.get_puts_chain_cached(symbol, raw)
    except Exception as exc:
        logger.warning("Put chain %s %s failed: %s", symbol, raw, exc)
        return None


def _load_covered_call(position: Position, spot: float, listed: dict[date, str], today: date) -> dict | None:
    window = [e for e in listed if 30 <= (e - today).days <= 45]
    if not window:
        return None
    expiration = min(window, key=lambda e: abs((e - today).days - 37.5))
    try:
        chain = options_chain_service.get_calls_chain_cached(position.symbol, listed[expiration])
        return estimate_covered_call(position, spot, expiration, chain, today)
    except Exception as exc:
        logger.warning("Covered call estimate for %s failed: %s", position.symbol, exc)
        return None


def _wanted_expirations(position, listed, filters, scan, kind, today) -> list[date]:
    wanted = {e for e in listed if expiration_in_window(e, position, filters, today)}
    if kind == INCOME:
        # Scanner scores are relative, so load its whole window to match what the scanner shows.
        wanted |= {e for e in listed if scan.min_dte <= (e - today).days <= scan.max_dte}
    wanted.discard(position.expiration)
    return sorted(wanted)


def analyze(
    position: Position,
    filters: RollFilters,
    *,
    scan: csp_scan_service.ScanFilters | None = None,
    contracts: int | None = None,
    today: date | None = None,
) -> dict:
    validate_filters(filters)
    scan = scan or csp_scan_service.ScanFilters()
    csp_scan_service.validate_scan_filters(scan)
    _check_contracts(position, contracts)
    today = today or date.today()
    if position.expiration < today:
        raise ValueError("This put has expired. Close it in the journal.")
    if position.premium <= 0:
        raise ValueError("The journal trade needs a premium received greater than zero.")

    spot, spot_date = _load_spot(position.symbol)
    listed = _listed_expirations(position.symbol)
    if position.expiration not in listed:
        raise LookupError(f"Yahoo lists no {position.symbol} options expiring {position.expiration.isoformat()}.")
    current = _load_chain(position.symbol, listed[position.expiration])
    if current is None:
        raise LookupError("Could not load the option chain for the current put. Try again shortly.")
    chains = {position.expiration: current}
    old = _require_quote(chains, position, spot, today, filters)

    kind = roll_kind(position, old, spot)
    window = [] if blocking_reason(position, old, kind, filters) else _wanted_expirations(
        position, listed, filters, scan, kind, today)
    wanted = window[:MAX_EXPIRATIONS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        earnings_f = pool.submit(csp_roll_events.get_earnings, position.symbol, today)
        call_f = pool.submit(_load_covered_call, position, spot, listed, today)
        loaded = list(pool.map(lambda e: _load_chain(position.symbol, listed[e]), wanted))
        earnings, covered_call = earnings_f.result(), call_f.result()
    chains.update({e: c for e, c in zip(wanted, loaded) if c is not None})

    result = analyze_chains(position, spot, chains, earnings, filters, today,
                            scan=scan, contracts=contracts, covered_call=covered_call)
    if spot_date and m.trading_days_between(spot_date, today) > 1:
        result["warnings"].insert(0, f"The stock price is from {spot_date.isoformat()} and may be stale.")
    missing = [e.isoformat() for e in wanted if e not in chains]
    if missing:
        result["warnings"].insert(0, f"Could not load these expirations: {', '.join(missing)}.")
    if len(window) > MAX_EXPIRATIONS:
        result["warnings"].append(f"Only the nearest {MAX_EXPIRATIONS} expirations were checked.")
    result["scanned_at"] = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    result["stale_after_minutes"] = STALE_MINUTES
    result["market_open"] = market_is_open()
    return result


def review(position: Position, today: date | None = None) -> list[dict]:
    """Active alerts for one position, loading only its own expiration."""
    today = today or date.today()
    if position.expiration < today or position.premium <= 0:
        return []
    spot, _ = _load_spot(position.symbol)
    raw = _listed_expirations(position.symbol).get(position.expiration)
    chain = _load_chain(position.symbol, raw) if raw else None
    return evaluate_alerts(position, find_current_quote(chain, position, spot, today), spot, today)
