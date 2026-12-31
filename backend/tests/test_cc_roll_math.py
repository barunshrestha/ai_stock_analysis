"""Every covered-call roll formula."""

from datetime import date

import pytest

from backend.services import cc_roll_math as m

approx = pytest.approx


def test_quote_math():
    assert m.mid_price(1.0, 1.2) == approx(1.1)
    assert m.spread_pct(0.95, 1.05) == approx(10)
    assert m.intrinsic_value(105, 100) == 5
    assert m.intrinsic_value(95, 100) == 0
    assert m.extrinsic_value(6.5, 105, 100) == approx(1.5)
    assert m.extrinsic_value(4.0, 105, 100) == 0


def test_net_roll():
    assert m.net_roll_mid(3.0, 2.5) == approx(0.5)
    assert m.net_roll_worst(2.9, 2.6) == approx(0.3)
    assert m.roll_fees(0.65, 3) == approx(3.9)
    assert m.net_roll_after_fees(0.5, 2, 2.6) == approx(97.4)
    assert m.net_roll_after_fees(-0.5, 1, 1.3) == approx(-51.3)


def test_old_call():
    assert m.realized_pnl(2.0, 0.5, 2) == approx(300)
    assert m.realized_pnl(2.0, 5.0, 1) == approx(-300)
    assert m.profit_captured(2.0, 1.0) == approx(0.5)
    with pytest.raises(ValueError):
        m.profit_captured(0, 1.0)


def test_days_added():
    today, old, new = date(2026, 3, 2), date(2026, 3, 20), date(2026, 4, 17)
    assert m.days_added(new, old, today) == 28
    assert m.days_added(old, old, today) == 0
    assert m.days_added(new, date(2026, 2, 20), today) == 46


def test_added_value():
    assert m.strike_gain(105, 100) == 5
    assert m.added_value_if_assigned(5, -1, 2, 2.6) == approx(797.4)
    assert m.annualized_added_value(100, 100, 1, 73) == approx(0.05)
    assert m.annualized_added_value(100, 100, 1, 0) is None
    assert m.extrinsic_gain(3.0, 1.0) == 2.0


def test_chain_totals():
    total = m.cumulative_premium(700, 250, 5)
    assert total == 445
    assert m.premium_per_share(total, 2) == approx(2.225)
    assert m.adjusted_breakeven(90, 400, 2) == approx(88)
    assert m.total_pnl_if_assigned(100, 90, 2, 400) == approx(2400)


def test_debit_ratio():
    assert m.debit_ratio(-1.0, 5) == approx(0.2)
    assert m.debit_ratio(1.0, 5) == 0
    assert m.debit_ratio(-1.0, 0) is None
    assert m.debit_ratio(-1.0, -5) is None


def test_coverage_and_trading_days():
    assert m.max_contracts(299) == 2
    assert m.max_contracts(99) == 0
    assert m.trading_days_between(date(2026, 3, 6), date(2026, 3, 9)) == 1  # Friday to Monday
    assert m.trading_days_between(date(2026, 3, 2), date(2026, 3, 2)) == 0
