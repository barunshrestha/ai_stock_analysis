"""Put roll rules, scoring, alerts, and earnings. No live Yahoo calls."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest

from backend.services import csp_roll_events as ev, csp_roll_service as s, csp_scan_service, options_chain_service
from backend.services import stock_service
from backend.services.csp_roll_events import Earnings

TODAY = date(2026, 3, 2)  # Monday
EXP = TODAY + timedelta(days=10)
LATER = TODAY + timedelta(days=40)
PRESETS = dict(s.PRESET_PROFILES)
CLEAR = Earnings(date(2026, 8, 1), False, ev.KNOWN)


def pos(**kw):
    base = s.Position("TEST", 100, EXP, 2, 2.0, EXP - timedelta(days=20), cash_available=1000,
                      max_purchase_price=110, account_value=200_000, cumulative_premium=400)
    return replace(base, **kw)


def q(strike=100, exp=EXP, mid=3.0, delta=0.6, oi=1000, half=0.05):
    return s.Quote(strike, exp, mid - half, mid + half, oi, delta)


def row(strike=100, mid=3.0, delta=0.6, oi=1000, iv=0.35, **kw):
    return {"strike": strike, "bid": mid - 0.05, "ask": mid + 0.05, "delta": -delta, "openInterest": oi,
            "impliedVolatility": iv, **kw}


def frame(*rows):
    return pd.DataFrame(list(rows))


# Defensive setup: spot 99, old intrinsic 1 and extrinsic 2.
OLD = q()
NEW = q(98, LATER, 3.5, 0.45)
# Income setup: spot 110.
OLD_I = q(mid=1.0, delta=0.1)
NEW_I = q(100, LATER, 2.0, 0.2)


def evaluate(new=NEW, *, position=None, old=OLD, spot=99, earnings=CLEAR, kind=s.DEFENSIVE, n=None,
             scanner=None, **f):
    position = position or pos()
    filters = s.RollFilters(**{"min_score": 0, **f})
    ctx = s.Context(position, old, spot, earnings, filters, kind, TODAY, n or position.contracts, scanner)
    return s.evaluate_candidate(ctx, new)


def income(new=NEW_I, **kw):
    kw.setdefault("scanner", {(new.expiration, new.strike): 80.0})
    return evaluate(new, old=kw.pop("old", OLD_I), spot=kw.pop("spot", 110), kind=s.INCOME, **kw)


def analyze(chains, position=None, spot=99, earnings=CLEAR, **f):
    extra = {k: f.pop(k) for k in ("scan", "contracts") if k in f}
    return s.analyze_chains(position or pos(), spot, chains, earnings, s.RollFilters(**f), TODAY, **extra)


def defensive_chains(*new):
    return {EXP: frame(row()), LATER: frame(*(new or (row(98, 3.5, 0.45),)))}


def triggers(position=None, quote=None, spot=120, today=TODAY, rate=0.05):
    return [a["trigger"] for a in s.evaluate_alerts(position or pos(), quote, spot, today, rate)]


def test_presets_match_the_issue():
    def values(name):
        f = PRESETS[name]
        assert not f.allow_roll_up and not f.allow_debit
        return (f.min_net_credit, f.max_days_added, f.max_dte, f.min_annualized_pct, f.min_open_interest,
                f.max_spread_pct, f.earnings_mode, f.max_defensive_rolls, f.max_concentration_pct, f.min_score)

    assert values("Conservative") == (0.20, 45, 60, 10, 500, 10, "exclude", 1, 10, 50)
    assert values("Balanced") == (0.10, 60, 90, 8, 300, 15, "exclude", 2, 20, 40)
    assert values("Aggressive") == (0.05, 90, 120, 6, 100, 20, "warn", 3, 30, 30)
    assert s.filters_from_dict(s.filters_to_dict(PRESETS["Aggressive"])) == PRESETS["Aggressive"]


@pytest.mark.parametrize("bad", [{"max_dte": -1}, {"min_score": 101}, {"earnings_mode": "x"},
                                 {"risk_free_rate_pct": 30}, {"min_net_credit": float("nan")}])
def test_invalid_filters(bad):
    with pytest.raises(ValueError):
        s.validate_filters(s.RollFilters(**bad))


# ---------- Alerts ----------


def test_profit_take_at_exactly_50_percent():
    assert "profit_take" in triggers(quote=q(mid=1.0, delta=0.2))
    assert "profit_take" not in triggers(quote=q(mid=1.02, delta=0.2))


def test_time_alert():
    assert "time" in triggers(pos(open_date=EXP - timedelta(days=30)), today=EXP - timedelta(days=21))
    assert "time" not in triggers(pos(open_date=EXP - timedelta(days=29)))
    assert "time" not in triggers(pos(open_date=EXP - timedelta(days=60)), today=EXP - timedelta(days=22))


def test_challenged():
    assert "challenged" in triggers(quote=q(mid=2, delta=0.45))
    assert "challenged" not in triggers(quote=q(mid=2, delta=0.44))
    assert "challenged" in triggers(spot=102)
    assert "challenged" not in triggers(spot=102.1)


def test_early_assignment():
    # 10 days of carry on 100 at 5% is about 0.137.
    assert "early_assignment" in triggers(quote=q(mid=5.12), spot=95)
    assert "early_assignment" not in triggers(quote=q(mid=5.15), spot=95)
    assert "early_assignment" in triggers(quote=q(mid=5.09), spot=95, rate=0.0)
    assert "early_assignment" not in triggers(quote=q(mid=5.12), spot=95, rate=0.0)
    assert "early_assignment" not in triggers(quote=q(mid=0.06), spot=101)


def test_near_expiration_and_loss_limit():
    assert "near_expiration" in triggers(spot=99, today=EXP - timedelta(days=5))
    assert "near_expiration" not in triggers(spot=101, today=EXP - timedelta(days=5))
    assert triggers(quote=q(mid=6.0), spot=96)[0] == "loss_limit"
    assert "loss_limit" not in triggers(quote=q(mid=5.9), spot=96)


# ---------- Rules ----------


def test_roll_types():
    assert s.classify_roll(100, EXP, 100, LATER) == s.ROLL_OUT
    assert s.classify_roll(100, EXP, 95, LATER) == s.ROLL_DOWN_OUT
    assert s.classify_roll(100, EXP, 95, EXP) == s.ROLL_DOWN
    assert s.classify_roll(100, EXP, 105, LATER) == s.ROLL_UP_OUT
    assert s.classify_roll(100, EXP, 105, EXP) is None
    assert s.classify_roll(100, LATER, 95, EXP) is None


def test_up_and_out_only_for_income_when_enabled():
    up = q(102, LATER, 2.5, 0.22)
    rich = pos(cash_available=5000)
    assert income(up, position=rich) == (None, None)
    assert income(up, position=rich, allow_roll_up=True)[0]["cash_freed"] == -400
    assert evaluate(q(102, LATER, 6, 0.4), allow_roll_up=True) == (None, None)


def test_day_limits():
    f = s.RollFilters()
    assert s.expiration_in_window(EXP + timedelta(days=60), pos(), f, TODAY)
    assert not s.expiration_in_window(EXP + timedelta(days=61), pos(), f, TODAY)
    assert not s.expiration_in_window(LATER, pos(), replace(f, max_dte=39), TODAY)


def test_defensive_candidate_fields():
    c, failed = evaluate()
    assert failed is None
    assert c["days_added"] == 30 and c["net_mid"] == 0.5 and c["net_worst"] == 0.4
    assert c["fees"] == 2.6 and c["net_after_fees"] == 97.4 and c["realized_pnl"] == -200
    assert c["extrinsic_gain"] == 1.5
    assert c["annualized_extrinsic_gain_pct"] == pytest.approx(1.5 / 98 * 365 / 30 * 100, abs=0.01)
    assert c["added_value"] == 497.4 and c["cash_secured"] == 19600 and c["cash_freed"] == 400
    assert c["effective_cost"] == pytest.approx(98 - 497.4 / 200, abs=0.01)
    assert c["earnings_date"] == "2026-08-01"


def test_liquidity_boundaries():
    assert evaluate(replace(NEW, open_interest=300))[0]
    assert evaluate(replace(NEW, open_interest=299))[1] == "min_open_interest"
    assert evaluate(q(98, LATER, 3.5, 0.45, half=0.3))[1] == "max_spread"


def test_min_credit_is_after_fees():
    assert evaluate(q(98, LATER, 3.1, 0.45), fee_per_contract=0)[0]
    assert evaluate(q(98, LATER, 3.1, 0.45))[1] == "min_net_credit"


def test_debit_rolls():
    debit = q(96, LATER, 2.0, 0.4)  # $1 debit on a $4 drop
    assert evaluate(debit)[1] == "min_net_credit"
    c, _ = evaluate(debit, spot=98, allow_debit=True, fee_per_contract=0)
    assert c["net_mid"] == -1 and any(b["label"] == "Worst fill is a debit" for b in c["score_breakdown"])
    assert evaluate(debit, allow_debit=True)[1] == "debit_limit"
    assert evaluate(q(100, LATER, 2.9, 0.5), allow_debit=True)[1] == "debit_limit"
    assert evaluate(q(98, LATER, 3.05, 0.45), allow_debit=True)[1] == "min_net_credit"


def test_extrinsic_rules():
    assert income(q(90, LATER, 0.9, 0.2), allow_debit=True)[1] == "extrinsic_gain"
    assert evaluate(min_annualized_pct=19)[1] == "min_annualized"
    same_day, _ = evaluate(q(98, EXP, 3.5, 0.45), min_annualized_pct=500)
    assert same_day["annualized_extrinsic_gain_pct"] is None and same_day["score"] > 0


def test_defensive_delta_must_decrease():
    assert evaluate(replace(NEW, delta=0.6))[1] == "delta_decrease"
    assert evaluate(replace(NEW, delta=None))[1] == "delta_missing"


def test_income_rules():
    assert income()[0]["scanner_score"] == 80
    assert income(scanner={})[1] == "scanner"
    assert income(spot=100)[1] == "below_spot"


def test_cash_and_max_price():
    assert income(q(102, LATER, 2.5, 0.22), position=pos(cash_available=399), allow_roll_up=True)[1] == "cash"
    assert income(q(102, LATER, 2.5, 0.22), position=pos(cash_available=400), allow_roll_up=True)[0]
    assert evaluate(position=pos(max_purchase_price=95))[1] == "max_price"
    assert income(position=pos(wants_to_own=False, max_purchase_price=None))[0]


def test_min_score():
    assert evaluate(min_score=100)[1] == "min_score"


def test_fewer_contracts():
    c, _ = evaluate(n=1, position=pos(cash_available=0))
    assert c["fees"] == 1.95 and c["net_after_fees"] == 350 - 600 - 1.95
    assert c["cash_freed"] == 10200 and c["realized_pnl"] == -200 and c["added_value"] == 248.7
    assert c["effective_cost"] == pytest.approx(98 - 148.05 / 100, abs=0.01)
    with pytest.raises(ValueError):
        analyze(defensive_chains(), contracts=3)


# ---------- Scoring ----------


def score(**kw):
    args = dict(kind=s.DEFENSIVE, new_strike=100, contracts=1, added_value=1000, extrinsic_gain=5,
                delta_reduction=0.5, scanner_score=100, added_days=30, new_dte=40, open_interest=10000,
                spread=1, earnings=False, worst_is_debit=False)
    return s.score_roll(**{**args, **kw})


def test_score_weights_penalties_and_clamp():
    for kind in (s.DEFENSIVE, s.INCOME):
        full, parts = score(kind=kind)
        assert sum(p["max"] for p in parts) == 100 and full == 95
        assert score(kind=kind, earnings=True, worst_is_debit=True)[0] == 75
    low, _ = score(added_value=0, extrinsic_gain=0, delta_reduction=0, added_days=100, open_interest=0,
                   spread=50, earnings=True)
    assert low == 0


# ---------- Full analysis ----------


def test_in_the_money_put_gets_defensive_rolls():
    r = analyze(defensive_chains(row(98, 3.5, 0.45), row(97, 3.3, 0.42), row(100, 4.5, 0.5)))
    assert r["roll_kind"] == s.DEFENSIVE and r["total_matches"] == 3
    by_id = {c["id"]: c for c in r["candidates"]}
    assert by_id[r["highlights"]["best_credit"]]["strike"] == 100
    assert by_id[r["highlights"]["lowest_strike_credit"]]["strike"] == 97
    assert by_id[r["highlights"]["best_credit"]]["in_the_money"]
    scores = [c["score"] for c in r["candidates"]]
    assert scores == sorted(scores, reverse=True)
    assert any("Still ITM" in w for w in r["warnings"])
    assert any("wash sale" in w for w in r["warnings"])
    assert "combined limit order" in r["order_guidance"]


def test_profit_take_gets_income_rolls_through_the_scanner():
    chains = {EXP: frame(row(100, 1.0, 0.1)), LATER: frame(row(100, 2.0, 0.2), row(99, 1.8, 0.3))}
    r = analyze(chains, spot=110)
    assert r["roll_kind"] == s.INCOME
    assert [c["strike"] for c in r["candidates"]] == [100]
    assert r["rejections"][0]["filter"] == "scanner"


def test_scanner_filters_skip_defensive_rolls():
    strict = csp_scan_service.ScanFilters(min_bid=50, min_iv_pct=200, min_otm_pct=50)
    assert analyze(defensive_chains(), scan=strict)["total_matches"] == 1


def test_no_roll_without_a_trigger():
    r = analyze({EXP: frame(row(100, 1.5, 0.2)), LATER: frame(row(100, 3, 0.2))}, spot=110)
    assert r["roll_kind"] is None and r["candidates"] == []
    assert set(r["alternatives"]) >= {"hold", "close", "assign"}


def test_insufficient_cash():
    chains = {EXP: frame(row(100, 1.0, 0.1)), LATER: frame(row(104, 3.0, 0.2))}
    r = analyze(chains, pos(cash_available=100), spot=110, allow_roll_up=True)
    assert r["rejections"] == [{"filter": "cash", "label": s.RULE_LABELS["cash"], "count": 1}]


def test_earnings_conflict():
    conflict = Earnings(LATER, True, ev.KNOWN)
    assert analyze(defensive_chains(), earnings=conflict)["rejections"][0]["filter"] == "earnings"
    r = analyze(defensive_chains(), earnings=conflict, earnings_mode="warn", min_score=0)
    assert r["candidates"][0]["earnings_before_expiration"]
    assert any("estimated" in w for w in r["warnings"])


def test_roll_limit():
    r = analyze(defensive_chains(), pos(roll_count=2, defensive_roll_count=2))
    assert r["candidates"] == [] and "limit of 2 defensive rolls" in r["empty_message"]
    assert any("limit reached" in w for w in r["warnings"])
    chains = {EXP: frame(row(100, 1.0, 0.1)), LATER: frame(row(100, 2.0, 0.2))}
    assert analyze(chains, pos(defensive_roll_count=2), spot=110)["total_matches"] == 1


def test_no_favorable_roll_suggestions():
    chains = defensive_chains(row(98, 3.5, 0.7))
    r = analyze(chains, pos(roll_count=1, defensive_roll_count=1))
    assert r["empty_message"].startswith("No favorable roll.") and "Delta must decrease" in r["empty_message"]
    assert r["suggestion"] == "assign"
    assert analyze(chains, pos(max_purchase_price=90))["suggestion"] == "close"
    r = analyze(chains, pos(wants_to_own=False))
    assert r["suggestion"] == "close" and "still want to own" in r["empty_message"]


def test_loss_limit_suggests_closing():
    r = analyze({EXP: frame(row(100, 6.0, 0.8)), LATER: frame(row(98, 6.5, 0.6))}, spot=95)
    assert r["loss_limit_hit"] and r["suggestion"] == "close"


def test_bad_quotes_and_adjusted_contracts():
    chains = defensive_chains(row(98, 3.5, 0.45, bid=0), row(97, 3.5, 0.45, ask=None),
                              row(96, 3.5, 0.45, contractSymbol="TEST1260411P00096000"))
    r = analyze(chains)
    assert {x["filter"]: x["count"] for x in r["rejections"]} == {"quote": 2, "nonstandard": 1}
    with pytest.raises(LookupError):
        analyze({EXP: frame(row(99))})


def test_concentration_warning():
    r = analyze(defensive_chains(), pos(account_value=None, account_type="ira"))
    assert any("cash in this account" in w for w in r["warnings"])
    assert not any("wash sale" in w for w in r["warnings"])
    assert r["candidates"][0]["over_concentrated"]


def test_covered_call_estimate():
    chain = frame(row(97, 4, 0.6), row(99, 3, 0.5), row(105, 1.5, 0.31), row(110, 0.8, 0.15))
    chain["delta"] = chain["delta"].abs()
    call = s.estimate_covered_call(pos(), 99, LATER, chain, TODAY)
    assert call["strike"] == 105 and call["premium"] == 300 and call["effective_cost_after"] == 96.5
    assert s.estimate_covered_call(pos(), 120, LATER, chain, TODAY) is None


# ---------- Market data ----------


def test_earnings_fallbacks():
    assert ev.build_earnings({"quoteType": "ETF"}, None, TODAY).status == ev.NOT_APPLICABLE
    assert ev.build_earnings({"quoteType": "EQUITY"}, None, TODAY).status == ev.UNKNOWN
    past = ev.build_earnings({"quoteType": "EQUITY"}, {"Earnings Date": [date(2026, 2, 1)]}, TODAY)
    assert past.date == date(2026, 5, 3) and past.estimated
    known = ev.build_earnings({"isEarningsDateEstimate": False}, {"Earnings Date": [LATER]}, TODAY)
    assert known.date == LATER and not known.estimated


def test_market_hours():
    assert s.market_is_open(datetime(2026, 3, 2, 15, 0, tzinfo=UTC))
    assert not s.market_is_open(datetime(2026, 3, 2, 22, 0, tzinfo=UTC))
    assert not s.market_is_open(datetime(2026, 3, 7, 15, 0, tzinfo=UTC))


def test_put_delta_uses_rate_and_rejects_zero():
    r = pd.Series({"strike": 100, "impliedVolatility": 0.3})
    assert csp_scan_service.put_delta(r, 100, 90, 0.10) < csp_scan_service.put_delta(r, 100, 90, 0.0)
    assert csp_scan_service.put_delta(pd.Series({"strike": 100, "delta": 0.0}), 100, 30) is None


def test_analyze_loads_scanner_window(monkeypatch):
    early = TODAY + timedelta(days=25)
    old_exp = TODAY + timedelta(days=28)
    chains = {old_exp.isoformat(): frame(row(100, 1.0, 0.1)), early.isoformat(): frame(row(95, 1.2, 0.15)),
              LATER.isoformat(): frame(row(100, 2.0, 0.2))}
    loaded = []
    monkeypatch.setattr(stock_service, "get_history", lambda *_: pd.DataFrame({"Close": [110.0]}, index=[pd.Timestamp(TODAY)]))
    monkeypatch.setattr(options_chain_service, "get_expirations", lambda _: list(chains))
    monkeypatch.setattr(options_chain_service, "get_puts_chain_cached", lambda _, e: loaded.append(e) or chains[e])
    monkeypatch.setattr(options_chain_service, "get_calls_chain_cached", lambda *_: frame(row(120, 1.0, 0.3)))
    monkeypatch.setattr(ev, "get_earnings", lambda *_: CLEAR)
    r = s.analyze(pos(expiration=old_exp), s.RollFilters(min_score=0), today=TODAY)
    assert early.isoformat() in loaded
    assert r["alternatives"]["assign"]["covered_call"]["strike"] == 120
    assert r["stale_after_minutes"] == 15 and r["scanned_at"].endswith("Z")
