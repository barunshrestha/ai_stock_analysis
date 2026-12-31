"""Formulas for cash-secured put rolls (issue #48).

Prices are per share. Dollar totals multiply by 100 × contracts. Nothing here rounds,
so filters compare exact values.
"""

from __future__ import annotations

from backend.services.cc_roll_math import (  # noqa: F401  (re-exported shared formulas)
    CONTRACT_MULTIPLIER,
    cumulative_premium,
    days_added,
    debit_ratio,
    extrinsic_gain,
    mid_price,
    net_roll_mid,
    net_roll_worst,
    premium_per_share,
    profit_captured,
    realized_pnl,
    shares_covered,
    spread_pct,
    trading_days_between,
)


def intrinsic_value(spot: float, strike: float) -> float:
    return max(strike - spot, 0.0)


def extrinsic_value(mid: float, spot: float, strike: float) -> float:
    return max(mid - intrinsic_value(spot, strike), 0.0)


def roll_fees(fee_per_contract: float, old_contracts: int, new_contracts: int) -> float:
    return fee_per_contract * (old_contracts + new_contracts)


def net_credit_after_fees(
    new_mid: float, old_mid: float, old_contracts: int, new_contracts: int, fees: float
) -> float:
    """Total dollars. Equals net roll × 100 × contracts − fees when both counts match."""
    return new_mid * shares_covered(new_contracts) - old_mid * shares_covered(old_contracts) - fees


def net_per_share_after_fees(net_mid: float, fee_per_contract: float) -> float:
    """Per-share result on the rolled contracts, so rolling fewer does not fail the credit rule."""
    return net_mid - 2 * fee_per_contract / CONTRACT_MULTIPLIER


def strike_reduction(old_strike: float, new_strike: float) -> float:
    return old_strike - new_strike


def cash_secured(strike: float, contracts: int) -> float:
    return strike * shares_covered(contracts)


def cash_freed(old_strike: float, new_strike: float, old_contracts: int, new_contracts: int) -> float:
    return cash_secured(old_strike, old_contracts) - cash_secured(new_strike, new_contracts)


def usable_cash(free_cash: float, old_collateral: float, net_total: float) -> float:
    """Cash that can secure the new put. A debit reduces it; a credit is not relied on."""
    return free_cash + old_collateral + min(net_total, 0.0)


def annualized_extrinsic_gain(gain: float, new_strike: float, added_days: int) -> float | None:
    if added_days <= 0:
        return None
    return gain / new_strike * 365 / added_days


def added_value_if_assigned(reduction: float, net_mid: float, contracts: int, fees: float) -> float:
    return (reduction + net_mid) * shares_covered(contracts) - fees


def effective_cost(strike: float, cumulative: float, contracts: int) -> float:
    return strike - premium_per_share(cumulative, contracts)


def estimated_carry(strike: float, rate: float, dte: int) -> float:
    return strike * rate * max(dte, 0) / 365
