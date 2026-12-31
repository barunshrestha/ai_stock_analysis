from datetime import date

import pytest

from backend.services import csp_roll_math as m

approx = pytest.approx


def test_prices():
    assert m.mid_price(1.0, 1.2) == approx(1.1)
    assert m.intrinsic_value(95, 100) == 5
    assert m.intrinsic_value(105, 100) == 0
    assert m.extrinsic_value(6.5, 95, 100) == approx(1.5)
    assert m.extrinsic_value(4.9, 95, 100) == 0


def test_roll_credit_and_pnl():
    assert m.net_roll_mid(3.5, 3.0) == approx(0.5)
    assert m.net_roll_worst(3.4, 3.1) == approx(0.3)
    fees = m.roll_fees(0.65, 2, 2)
    assert fees == approx(2.6)
    assert m.net_credit_after_fees(3.5, 3.0, 2, 2, fees) == approx(97.4)
    assert m.net_per_share_after_fees(0.5, 0.65) * 200 == approx(97.4)
    assert m.realized_pnl(2.0, 3.0, 2) == -200
    assert m.profit_captured(2.0, 1.0) == 0.5


def test_days_added():
    today, old, new = date(2026, 3, 1), date(2026, 3, 10), date(2026, 4, 9)
    assert m.days_added(new, old, today) == 30
    assert m.days_added(old, old, today) == 0
    assert m.days_added(new, date(2026, 2, 1), today) == 39


def test_cash():
    assert m.strike_reduction(100, 95) == 5
    assert m.cash_secured(95, 2) == 19000
    assert m.cash_freed(100, 95, 2, 2) == 1000
    assert m.cash_freed(100, 95, 2, 1) == 10500
    assert m.usable_cash(500, 10000, 100) == 10500
    assert m.usable_cash(500, 10000, -100) == 10400


def test_value():
    assert m.extrinsic_gain(2.5, 1.0) == 1.5
    assert m.annualized_extrinsic_gain(1.0, 100, 73) == approx(0.05)
    assert m.annualized_extrinsic_gain(1.0, 100, 0) is None
    assert m.added_value_if_assigned(5, 0.5, 2, 2.6) == approx(1097.4)


def test_chain_and_carry():
    total = m.cumulative_premium(900, 500, 4)
    assert total == 396
    assert m.effective_cost(100, total, 2) == approx(98.02)
    assert m.estimated_carry(100, 0.05, 73) == approx(1.0)
