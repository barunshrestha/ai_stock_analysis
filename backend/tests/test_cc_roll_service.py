"""Roll filters, scoring, alerts, and events. No live Yahoo calls."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest

from backend.services import cc_roll_events, cc_roll_service as s, options_chain_service, stock_service
from backend.services.cc_roll_events import RollEvents

TODAY = date(2026, 3, 2)  # Monday
EXP = date(2026, 3, 20)
LATER = date(2026, 4, 17)
PRESETS = dict(s.PRESET_PROFILES)
NO_EVENTS = RollEvents()


def pos(**kw):
    base = s.Position("TEST", 100, EXP, 2, 2.0, date(2026, 2, 23), 80, "taxable", "keep_shares", 400, 0)
    return replace(base, **kw)


def q(strike=100, exp=EXP, mid=3.0, delta=0.6, oi=1000, half=0.05, **kw):
    return s.Quote(strike, exp, kw.get("bid", mid - half), kw.get("ask", mid + half), oi, delta, kw.get("last_trade"))


def row(strike=100, mid=3.0, delta=0.6, oi=1000, **kw):
    return {"strike": strike, "bid": mid - 0.05, "ask": mid + 0.05, "delta": delta, "openInterest": oi, **kw}


def frame(*rows):
    return pd.DataFrame(list(rows))


def evaluate(new, *, position=None, old=None, spot=101, events=NO_EVENTS, mode=s.DEFENSIVE, below=False, **f):
    filters = s.RollFilters(**{"min_score": 0, **f})
    return s.evaluate_candidate(position or pos(), old or q(), new, spot, events, filters, mode, TODAY, below)


def triggers(position=None, quote=None, spot=90, events=NO_EVENTS, today=TODAY):
    return {a["trigger"] for a in s.evaluate_alerts(position or pos(), quote, spot, events, today)}


def test_presets_match_the_issue():
    def values(name):
        f = PRESETS[name]
        return (f.max_days_added, f.max_dte, f.min_net_credit, f.max_debit_ratio_pct, f.delta_min,
                f.delta_max, f.min_open_interest, f.max_spread_pct, f.earnings_mode, f.min_score)

    assert values("Conservative") == (45, 90, 0.10, 0, 0.10, 0.20, 500, 10, "exclude", 50)
    assert values("Balanced") == (90, 120, 0.0, 0, 0.15, 0.30, 200, 15, "warn", 40)
    assert values("Aggressive") == (180, 210, -1.0, 25, 0.20, 0.40, 100, 20, "warn", 30)


@pytest.mark.parametrize("bad", [{"delta_min": 0.5}, {"max_dte": -1}, {"min_score": 101},
                                 {"earnings_mode": "x"}, {"fee_per_contract": -1}, {"min_net_credit": float("nan")}])
def test_invalid_filters(bad):
    with pytest.raises(ValueError):
        s.validate_filters(s.RollFilters(**bad))


def test_filters_round_trip():
    f = PRESETS["Aggressive"]
    assert s.filters_from_dict(s.filters_to_dict(f)) == f


# ---------- Alerts ----------


def test_profit_take_at_exactly_50_percent():
    assert "profit_take" in triggers(quote=q(mid=1.0, delta=0.2))
    assert "profit_take" not in triggers(quote=q(mid=1.02, delta=0.2))


def test_time_alert_needs_30_day_original_term():
    assert "time" in triggers(pos(open_date=EXP - timedelta(days=30)))
    assert "time" not in triggers(pos(open_date=EXP - timedelta(days=29)))
    assert "time" not in triggers(pos(open_date=EXP - timedelta(days=60)), today=EXP - timedelta(days=22))


def test_challenged_alert():
    assert "challenged" in triggers(spot=98)
    assert "challenged" not in triggers(spot=97.9)
    assert "challenged" in triggers(quote=q(mid=3, delta=0.5))


def test_itm_near_expiration():
    assert "near_expiration" in triggers(spot=105, today=EXP - timedelta(days=5))
    assert "near_expiration" not in triggers(spot=105, today=EXP - timedelta(days=6))
    assert "near_expiration" not in triggers(spot=99, today=EXP - timedelta(days=2))


def test_ex_dividend_alert():
    events = RollEvents(ex_dividend_date=date(2026, 3, 9), dividend_amount=1.0)  # 5 trading days
    assert "early_assignment" in triggers(quote=q(mid=5.5), spot=105, events=events)
    assert "early_assignment" not in triggers(quote=q(mid=6.5), spot=105, events=events)
    far = replace(events, ex_dividend_date=date(2026, 3, 10))
    assert "early_assignment" not in triggers(quote=q(mid=5.5), spot=105, events=far)


def test_low_extrinsic_itm_alert():
    assert "early_assignment" in triggers(quote=q(mid=5.05), spot=105)


def test_alerts_have_reasons_and_skip_expired():
    alerts = s.evaluate_alerts(pos(), q(mid=1.0, delta=0.2), 90, NO_EVENTS, TODAY)
    assert all(a["reason"] for a in alerts)
    assert triggers(spot=120, today=EXP + timedelta(days=1)) == set()


# ---------- Roll types and filters ----------


def test_roll_types():
    assert s.classify_roll(100, EXP, 100, LATER) == s.ROLL_OUT
    assert s.classify_roll(100, EXP, 105, LATER) == s.ROLL_UP_OUT
    assert s.classify_roll(100, EXP, 105, EXP) == s.ROLL_UP
    assert s.classify_roll(100, EXP, 95, LATER) == s.ROLL_DOWN_OUT
    assert s.classify_roll(100, EXP, 95, EXP) is None
    assert s.classify_roll(100, EXP, 105, TODAY) is None


def test_roll_down_off_by_default():
    new = q(95, LATER, 8.0)
    assert evaluate(new) == (None, None)
    assert evaluate(new, allow_roll_down=True)[0]["roll_type"] == s.ROLL_DOWN_OUT


def test_cost_basis_floor_and_override():
    p, new = pos(cost_basis=96), q(95, LATER, 8.0)
    assert evaluate(new, position=p, allow_roll_down=True)[1] == "cost_basis"
    assert evaluate(new, position=p, allow_roll_down=True, below=True)[0]["below_cost_basis"]
    assert evaluate(q(100, LATER, 4.0), position=pos(cost_basis=100))[0]


def test_day_limits():
    f = s.RollFilters(max_days_added=28, max_dte=46)
    assert s.expiration_in_window(LATER, pos(), f, TODAY)
    assert not s.expiration_in_window(LATER, pos(), replace(f, max_days_added=27), TODAY)
    assert not s.expiration_in_window(LATER, pos(), replace(f, max_dte=45), TODAY)


def test_min_net_credit():
    assert evaluate(q(100, LATER, 3.1), min_net_credit=0.10)[0]
    assert evaluate(q(100, LATER, 3.05), min_net_credit=0.10)[1] == "min_net_credit"


def test_debit_roll():
    limits = {"min_net_credit": -1.0, "max_debit_ratio_pct": 25}
    c, _ = evaluate(q(104, LATER, 2.0), **limits)
    assert c["net_mid"] == -1.0 and c["debit_ratio_pct"] == 25 and c["net_after_fees"] == -202.6
    assert evaluate(q(103, LATER, 2.0), **limits)[1] == "max_debit_ratio"
    assert evaluate(q(100, LATER, 2.9), **limits)[1] == "max_debit_ratio"


def test_target_delta_only_for_income():
    new = q(100, LATER, 4.0, delta=0.6)
    assert evaluate(new)[0]
    assert evaluate(new, mode=s.INCOME)[1] == "target_delta"
    assert evaluate(q(100, LATER, 4.0, delta=0.30), mode=s.INCOME)[0]
    assert evaluate(q(100, LATER, 4.0, delta=None))[1] == "delta_missing"


def test_liquidity_filters():
    assert evaluate(q(100, LATER, 4.0, oi=200))[0]
    assert evaluate(q(100, LATER, 4.0, oi=199))[1] == "min_open_interest"
    assert evaluate(q(100, LATER, bid=3.7, ask=4.3))[0]  # exactly 15%
    assert evaluate(q(100, LATER, bid=3.6, ask=4.4))[1] == "max_spread"


def test_earnings_filter_and_penalty():
    events = RollEvents(earnings_date=LATER)
    new = q(102, LATER, 4.0)
    assert evaluate(new, events=events, earnings_mode="exclude")[1] == "earnings"
    clean, _ = evaluate(new)
    flagged, _ = evaluate(new, events=events)
    assert flagged["earnings_before_expiration"]
    assert flagged["score"] == pytest.approx(clean["score"] - 10, abs=0.11)


def test_ex_dividend_risk_penalty():
    events = RollEvents(ex_dividend_date=date(2026, 4, 1), dividend_amount=5.0)
    clean, _ = evaluate(q(102, LATER, 4.0))
    flagged, _ = evaluate(q(102, LATER, 4.0), events=events)
    assert flagged["ex_dividend_risk"]
    assert flagged["score"] == pytest.approx(clean["score"] - 10, abs=0.11)


def test_min_score():
    new = q(102, LATER, 4.0)
    score = evaluate(new)[0]["score"]
    assert evaluate(new, min_score=score)[0]
    assert evaluate(new, min_score=score + 0.1)[1] == "min_score"


@pytest.mark.parametrize("contract,size,ok", [
    ("TEST260417C00100000", "REGULAR", True),
    ("TEST1260417C00100000", "REGULAR", False),
    ("TEST260417C00100000", "MINI", False),
    ("garbage", "REGULAR", False),
])
def test_standard_contracts(contract, size, ok):
    assert s.is_standard_contract({"contractSymbol": contract, "contractSize": size}, "TEST") is ok


def test_share_class_root():
    assert s.is_standard_contract({"contractSymbol": "BRKB260417C00500000"}, "BRK-B")


# ---------- Scoring ----------


def _score(**kw):
    args = dict(mode=s.DEFENSIVE, spot=100, contracts=1, added_value=300, extrinsic_gain=2.4, net_mid=2,
                old_delta=0.8, new_delta=0.2, added_days=30, new_dte=48, open_interest=5000, spread=2,
                filters=s.RollFilters(delta_min=0.15, delta_max=0.25), earnings=False, ex_dividend=False)
    return s.score_roll(**{**args, **kw})


@pytest.mark.parametrize("mode", [s.DEFENSIVE, s.INCOME])
def test_weights_sum_to_100(mode):
    _, parts = _score(mode=mode)
    assert sum(p["max"] for p in parts) == 100


def test_score_clamps():
    assert _score(added_value=0, net_mid=-5, new_delta=0.9, added_days=200, open_interest=0, spread=50,
                  earnings=True)[0] == 0
    assert _score(added_value=10_000, added_days=0, new_dte=10)[0] == 100


def test_scale():
    assert s.scale(5, 0, 10) == 0.5 and s.scale(0, 10, 0) == 1 and s.scale(20, 0, 10) == 1


# ---------- Full analysis ----------


def analyze(later_rows, position=None, spot=101, events=NO_EVENTS, **kw):
    chains = {EXP: frame(row()), LATER: frame(*later_rows)}
    return s.analyze_chains(position or pos(), spot, chains, events, s.RollFilters(min_score=0), TODAY, **kw)


def test_candidate_math():
    c = analyze([row(102, 3.5, 0.5)])["candidates"][0]
    assert c["net_mid"] == 0.5 and c["net_worst"] == 0.4
    assert c["fees"] == 2.6 and c["net_after_fees"] == 97.4
    assert c["realized_pnl"] == -200
    assert c["days_added"] == 28 and c["added_value"] == 497.4
    assert c["annualized_added_value_pct"] == pytest.approx(497.4 / 20000 * 365 / 28 * 100, abs=0.01)
    assert c["extrinsic_gain"] == 1.5
    assert c["cumulative_premium"] == 497.4
    assert c["total_pnl_if_assigned"] == 4897.4


def test_same_expiration_has_no_annualized_value():
    chains = {EXP: frame(row(), row(101, 3.0, 0.55))}
    c = s.analyze_chains(pos(), 101, chains, NO_EVENTS, s.RollFilters(min_score=0), TODAY)["candidates"][0]
    assert c["roll_type"] == s.ROLL_UP and c["annualized_added_value_pct"] is None


def test_scores_do_not_depend_on_other_candidates():
    alone = analyze([row(102, 3.5, 0.5)])["candidates"][0]
    crowd = analyze([row(100, 6.0, 0.6), row(102, 3.5, 0.5)])["candidates"]
    assert next(c for c in crowd if c["strike"] == 102)["score"] == alone["score"]


def test_highlights_and_alternatives():
    r = analyze([row(100, 5.0, 0.6), row(103, 3.2, 0.45)])
    assert r["highlights"]["best_credit"] == "2026-04-17_100"
    assert r["highlights"]["highest_strike_credit"] == "2026-04-17_103"
    assert r["highlights"]["shortest"] == r["candidates"][0]["id"]
    assert r["alternatives"]["hold"]["pnl_if_assigned"] == 4400
    assert r["alternatives"]["close"]["cost_mid"] == 601.3
    assert r["alternatives"]["roll"]["id"] == r["candidates"][0]["id"]


def test_bad_quotes_rejected():
    r = analyze([row(101, bid=0, ask=4), row(102, bid=4, ask=None), row(103, bid=5, ask=4)])
    assert r["candidates"] == [] and r["rejections"][0] == {"filter": "quote", "label": "Valid bid and ask", "count": 3}


def test_no_valid_candidates():
    r = analyze([row(105, 1.0), row(110, 0.5), row(100, 4.0, oi=1)])
    assert "Minimum net credit" in r["empty_message"] and "assignment or closing" in r["empty_message"]
    assert r["alternatives"]["roll"] is None


def test_current_call_needs_exact_strike_but_accepts_zero_bid():
    assert s.find_current_quote(frame(row(101)), pos(), 90, TODAY) is None
    assert s.find_current_quote(frame(row(100, bid=0, ask=0.05)), pos(), 90, TODAY).mid == 0.025
    with pytest.raises(LookupError):
        s.analyze_chains(pos(), 90, {EXP: frame(row(101))}, NO_EVENTS, s.RollFilters(), TODAY)


def test_split_across_accounts_uses_each_accounts_basis():
    ira = analyze([row(102, 3.5, 0.5)], pos(account_type="ira", cost_basis=110))
    taxable = analyze([row(102, 3.5, 0.5)])
    assert ira["candidates"] == [] and len(taxable["candidates"]) == 1
    assert "IRA" in ira["warnings"][0] and "qualified covered calls" in taxable["warnings"][0]


def test_warnings_and_goal_mapping():
    r = analyze([row(100, 5.0, 0.25)], pos(roll_count=3, goal="willing_to_sell"),
                events=RollEvents(earnings_date=LATER, earnings_estimated=True))
    assert r["scoring_mode"] == s.INCOME and r["candidates"][0]["in_the_money"]
    text = " ".join(r["warnings"])
    assert "rolled 3 times" in text and "estimated" in text


def test_analyze_loads_only_the_window(monkeypatch):
    fetched = []
    monkeypatch.setattr(stock_service, "get_history",
                        lambda *_: pd.DataFrame({"Close": [101.0]}, index=pd.to_datetime(["2026-02-20"])))
    monkeypatch.setattr(options_chain_service, "get_expirations", lambda _: ["2026-03-13", "2026-03-20", "2026-04-17", "2027-01-15"])

    def chain(_sym, exp):
        fetched.append(exp)
        return frame(row()) if exp == "2026-03-20" else frame(row(102, 3.5, 0.5))

    monkeypatch.setattr(options_chain_service, "get_calls_chain_cached", chain)
    monkeypatch.setattr(cc_roll_events, "get_roll_events", lambda *_: NO_EVENTS)
    r = s.analyze(pos(), s.RollFilters(min_score=0), today=TODAY)
    assert sorted(fetched) == ["2026-03-20", "2026-04-17"]
    assert "stale" in r["warnings"][0] and r["scanned_at"].endswith("Z")
    with pytest.raises(ValueError):
        s.analyze(pos(), s.RollFilters(), today=EXP + timedelta(days=1))


# ---------- Events ----------

HISTORY = [(date(2025, 3, 14), 0.5), (date(2025, 6, 13), 0.5), (date(2025, 9, 15), 0.5), (date(2025, 12, 12), 0.53)]


def test_projected_dividend():
    e = cc_roll_events.build_events({}, None, HISTORY, TODAY)
    assert e.ex_dividend_estimated and e.dividend_amount == 0.53
    assert date(2026, 3, 10) <= e.ex_dividend_date <= date(2026, 3, 16)
    assert cc_roll_events.project_ex_dividend(HISTORY, date(2027, 3, 1)) is None
    assert cc_roll_events.project_ex_dividend(HISTORY[:2], TODAY) is None


def test_declared_dividend_uses_utc():
    ts = datetime(2026, 3, 13, tzinfo=UTC).timestamp()
    e = cc_roll_events.build_events({"exDividendDate": ts}, {"Ex-Dividend Date": date(2026, 3, 12)}, HISTORY, TODAY)
    assert e.ex_dividend_date == date(2026, 3, 13) and not e.ex_dividend_estimated


def test_earnings_estimate_flag():
    cal = {"Earnings Date": [LATER]}
    assert not cc_roll_events.build_events({"isEarningsDateEstimate": False}, cal, [], TODAY).earnings_estimated
    assert cc_roll_events.build_events({"isEarningsDateEstimate": True}, cal, [], TODAY).earnings_estimated
    assert cc_roll_events.build_events({}, cal, [], TODAY).earnings_estimated
