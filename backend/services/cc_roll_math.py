"""Formulas for covered-call rolls (issue #47).

Prices are per share. Dollar totals multiply by 100 × contracts. Nothing here rounds,
so filters compare exact values.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

CONTRACT_MULTIPLIER = 100


def shares_covered(contracts: int) -> int:
    return CONTRACT_MULTIPLIER * contracts


def max_contracts(shares_owned: float) -> int:
    """Whole contracts the shares in one account can cover."""
    return max(math.floor(shares_owned / CONTRACT_MULTIPLIER), 0)


def mid_price(bid: float, ask: float) -> float:
    return (bid + ask) / 2


def spread_pct(bid: float, ask: float) -> float:
    mid = mid_price(bid, ask)
    return (ask - bid) / mid * 100 if mid > 0 else math.inf


def intrinsic_value(spot: float, strike: float) -> float:
    return max(spot - strike, 0.0)


def extrinsic_value(mid: float, spot: float, strike: float) -> float:
    return max(mid - intrinsic_value(spot, strike), 0.0)


def net_roll_mid(new_mid: float, old_mid: float) -> float:
    """Positive is a credit."""
    return new_mid - old_mid


def net_roll_worst(new_bid: float, old_ask: float) -> float:
    return new_bid - old_ask


def roll_fees(fee_per_contract: float, contracts: int) -> float:
    """A roll has two legs: buy to close and sell to open."""
    return fee_per_contract * 2 * contracts


def net_roll_after_fees(net_mid: float, contracts: int, fees: float) -> float:
    return net_mid * shares_covered(contracts) - fees


def realized_pnl(premium: float, buyback: float, contracts: int) -> float:
    return (premium - buyback) * shares_covered(contracts)


def profit_captured(premium: float, old_mid: float) -> float:
    if premium <= 0:
        raise ValueError("Premium received must be greater than zero.")
    return (premium - old_mid) / premium


def days_added(new_expiration: date, old_expiration: date, today: date) -> int:
    return (new_expiration - max(old_expiration, today)).days


def strike_gain(new_strike: float, old_strike: float) -> float:
    return new_strike - old_strike


def added_value_if_assigned(gain: float, net_mid: float, contracts: int, fees: float) -> float:
    return (gain + net_mid) * shares_covered(contracts) - fees


def annualized_added_value(
    added_value: float, old_strike: float, contracts: int, added_days: int
) -> float | None:
    """Fraction of the old strike's value per year. None when no days are added."""
    if added_days <= 0:
        return None
    return added_value / (old_strike * shares_covered(contracts)) * 365 / added_days


def extrinsic_gain(new_extrinsic: float, old_extrinsic: float) -> float:
    return new_extrinsic - old_extrinsic


def cumulative_premium(premiums: float, buybacks: float, fees: float) -> float:
    """All inputs in dollars."""
    return premiums - buybacks - fees


def premium_per_share(cumulative: float, contracts: int) -> float:
    return cumulative / shares_covered(contracts)


def adjusted_breakeven(cost_basis: float, cumulative: float, contracts: int) -> float:
    return cost_basis - premium_per_share(cumulative, contracts)


def total_pnl_if_assigned(strike: float, cost_basis: float, contracts: int, cumulative: float) -> float:
    return (strike - cost_basis) * shares_covered(contracts) + cumulative


def debit_ratio(net_mid: float, gain: float) -> float | None:
    """Debit paid per dollar of strike gained. A credit has a ratio of 0."""
    if gain <= 0:
        return None
    return max(-net_mid, 0.0) / gain


def trading_days_between(start: date, end: date) -> int:
    """Weekdays after `start` up to and including `end`. Market holidays are ignored."""
    days = 0
    current = start
    while current < end:
        current += timedelta(days=1)
        if current.weekday() < 5:
            days += 1
    return days
