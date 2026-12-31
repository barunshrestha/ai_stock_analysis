"""Options trade journal, pre-trade analysis, OCR parse, and market context."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from backend.auth import CurrentUser, get_current_user
from backend.deps import get_db
from backend.schemas.options import (
    STRATEGY_META,
    LegInput,
    OptionTradeClose,
    OptionTradeCreate,
    OptionTradeUpdate,
    ParseTextRequest,
    StrategyType,
)
from backend.schemas.cc import CcProfileCreate, CcProfileUpdate, CcScanFiltersIn, CcScanRequest
from backend.schemas.csp import (
    CspProfileCreate,
    CspProfileUpdate,
    CspScanFiltersIn,
    CspScanRequest,
    CspScreenRequest,
    TickerNoteUpsert,
)
from backend.services import (
    cc_scan_service,
    csp_analysis_service,
    csp_scan_service,
    market_context_service,
    options_advisory_service,
    options_image_parser_service,
    options_metrics_service,
    options_pretrade_service,
)

router = APIRouter(prefix="/api/options", tags=["options"], dependencies=[Depends(get_current_user)])


@router.get("/strategies")
def list_strategies():
    return {
        "strategies": [
            {"id": k, **v}
            for k, v in STRATEGY_META.items()
        ]
    }


@router.get("/market/context")
def market_context():
    return market_context_service.get_market_context()


@router.get("/ticker-notes/{ticker}")
def get_ticker_note(
    ticker: str,
    note_key: str = Query("liquidity", min_length=1, max_length=40),
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    note = db.get_ticker_analysis_note(user.id, ticker, note_key)
    if not note:
        return {"ticker": ticker.strip().upper(), "note_key": note_key, "content": "", "updated_at": None}
    return note


@router.put("/ticker-notes/{ticker}")
def upsert_ticker_note(
    ticker: str,
    body: TickerNoteUpsert,
    note_key: str = Query("liquidity", min_length=1, max_length=40),
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    saved = db.upsert_ticker_analysis_note(user.id, ticker, note_key, body.content)
    if not saved:
        raise HTTPException(status_code=500, detail="Could not save note.")
    return saved


@router.post("/csp/scan")
def csp_scan(req: CspScanRequest, db=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    filters = csp_scan_service.ScanFilters(
        min_bid=req.min_bid,
        min_open_interest=req.min_open_interest,
        delta_min=req.delta_min,
        delta_max=req.delta_max,
        min_iv_pct=req.min_iv_pct,
        min_otm_pct=req.min_otm_pct,
        min_score=req.min_score,
        min_dte=req.min_dte,
        max_dte=req.max_dte,
    )
    try:
        result = csp_scan_service.scan_puts(req.ticker, filters)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    saved = db.upsert_csp_scan(user.id, result)
    if not saved:
        raise HTTPException(status_code=500, detail="Scan finished but could not be saved.")
    return result


@router.get("/csp/scans")
def list_csp_scans(db=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return {"scans": db.list_csp_scans(user.id)}


def _scan_filters(raw: CspScanFiltersIn) -> csp_scan_service.ScanFilters:
    filters = csp_scan_service.filters_from_dict(raw.model_dump())
    csp_scan_service.validate_scan_filters(filters)
    return filters


def _profile_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("Profile name is required.")
    return cleaned


@router.get("/csp/profiles")
def list_csp_profiles(db=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return {"profiles": db.list_csp_profiles(user.id)}


@router.post("/csp/profiles")
def create_csp_profile(
    body: CspProfileCreate,
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    try:
        name = _profile_name(body.name)
        filters = csp_scan_service.filters_to_dict(_scan_filters(body.filters))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    saved, error = db.create_csp_profile(user.id, name, filters)
    if error == "duplicate":
        raise HTTPException(status_code=409, detail="A profile with that name already exists.")
    if not saved:
        raise HTTPException(status_code=500, detail="Could not save profile.")
    return saved


@router.patch("/csp/profiles/{profile_id}")
def update_csp_profile(
    profile_id: int,
    body: CspProfileUpdate,
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if body.name is None and body.filters is None:
        raise HTTPException(status_code=422, detail="Nothing to update.")
    try:
        name = _profile_name(body.name) if body.name is not None else None
        filters = (
            csp_scan_service.filters_to_dict(_scan_filters(body.filters))
            if body.filters is not None
            else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    saved, error = db.update_csp_profile(user.id, profile_id, name=name, filters=filters)
    if error == "missing":
        raise HTTPException(status_code=404, detail="Profile not found.")
    if error == "duplicate":
        raise HTTPException(status_code=409, detail="A profile with that name already exists.")
    if not saved:
        raise HTTPException(status_code=500, detail="Could not update profile.")
    return saved


@router.delete("/csp/profiles/{profile_id}")
def delete_csp_profile(
    profile_id: int,
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if not db.delete_csp_profile(user.id, profile_id):
        raise HTTPException(status_code=404, detail="Profile not found.")
    return {"ok": True}


def _cc_filters(raw: CcScanFiltersIn) -> cc_scan_service.ScanFilters:
    filters = cc_scan_service.filters_from_dict(raw.model_dump())
    cc_scan_service.validate_scan_filters(filters)
    return filters


@router.post("/cc/scan")
def cc_scan(
    req: CcScanRequest,
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    try:
        filters = _cc_filters(req.filters)
        result = cc_scan_service.scan_calls(req.ticker, filters, req.mode)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    saved = db.upsert_cc_scan(user.id, result)
    if not saved:
        raise HTTPException(status_code=500, detail="Scan finished but could not be saved.")
    return result


@router.get("/cc/scans")
def list_cc_scans(db=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return {"scans": db.list_cc_scans(user.id)}


@router.get("/cc/profiles")
def list_cc_profiles(db=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    return {"profiles": db.list_cc_profiles(user.id)}


@router.post("/cc/profiles")
def create_cc_profile(
    body: CcProfileCreate,
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    try:
        name = _profile_name(body.name)
        filters = cc_scan_service.filters_to_dict(_cc_filters(body.filters))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    saved, error = db.create_cc_profile(user.id, name, filters)
    if error == "duplicate":
        raise HTTPException(status_code=409, detail="A profile with that name already exists.")
    if not saved:
        raise HTTPException(status_code=500, detail="Could not save profile.")
    return saved


@router.patch("/cc/profiles/{profile_id}")
def update_cc_profile(
    profile_id: int,
    body: CcProfileUpdate,
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if body.name is None and body.filters is None:
        raise HTTPException(status_code=422, detail="Nothing to update.")
    try:
        name = _profile_name(body.name) if body.name is not None else None
        filters = (
            cc_scan_service.filters_to_dict(_cc_filters(body.filters))
            if body.filters is not None
            else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    saved, error = db.update_cc_profile(user.id, profile_id, name=name, filters=filters)
    if error == "missing":
        raise HTTPException(status_code=404, detail="Profile not found.")
    if error == "duplicate":
        raise HTTPException(status_code=409, detail="A profile with that name already exists.")
    if not saved:
        raise HTTPException(status_code=500, detail="Could not update profile.")
    return saved


@router.delete("/cc/profiles/{profile_id}")
def delete_cc_profile(
    profile_id: int,
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    if not db.delete_cc_profile(user.id, profile_id):
        raise HTTPException(status_code=404, detail="Profile not found.")
    return {"ok": True}


@router.post("/csp/screen")
def csp_screen(req: CspScreenRequest):
    try:
        return csp_analysis_service.analyze_stock_for_strategy(
            req.ticker, req.strategy or "cash_secured_put"
        ).model_dump()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/trades/{trade_id}/monitor")
def monitor_trade(trade_id: int, db=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    trade = db.get_options_trade(user.id, trade_id)
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")
    if trade["status"] != "open":
        raise HTTPException(status_code=422, detail="Monitoring is only for open trades.")
    strategy = trade["strategy_type"]
    if strategy not in ("cash_secured_put", "short_put", "covered_call"):
        raise HTTPException(
            status_code=422,
            detail="Monitoring supports cash-secured puts, short puts, and covered calls.",
        )

    from datetime import date as date_cls

    strike = trade["legs"][0]["strike"] if trade.get("legs") else trade["metrics"].get("short_strike")
    if not strike:
        raise HTTPException(status_code=422, detail="Trade has no strike on file.")
    exp = date_cls.fromisoformat(trade["expiration_date"])
    try:
        if strategy == "covered_call":
            result = csp_analysis_service.monitor_active_covered_call(
                trade["ticker"],
                float(strike),
                exp,
                float(trade["net_credit_debit"]),
            )
        else:
            result = csp_analysis_service.monitor_active_csp(
                trade["ticker"],
                float(strike),
                exp,
                float(trade["net_credit_debit"]),
            )
        return result.model_dump()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/monitoring/summary")
def monitoring_summary(db=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Alert badges for open short-premium trades in the journal."""
    trades = db.list_options_trades(user.id, status="open")
    alerts = []
    from datetime import date as date_cls

    for t in trades:
        strategy = t["strategy_type"]
        if strategy not in ("cash_secured_put", "short_put", "covered_call"):
            continue
        strike = t["legs"][0]["strike"] if t.get("legs") else None
        if not strike:
            continue
        try:
            exp = date_cls.fromisoformat(t["expiration_date"])
            credit = float(t["net_credit_debit"])
            if strategy == "covered_call":
                mon = csp_analysis_service.monitor_active_covered_call(
                    t["ticker"], float(strike), exp, credit
                )
            else:
                mon = csp_analysis_service.monitor_active_csp(
                    t["ticker"], float(strike), exp, credit
                )
            if mon.trigger_close_alert or mon.breached:
                alerts.append(
                    {
                        "trade_id": t["id"],
                        "ticker": t["ticker"],
                        "trigger_close_alert": mon.trigger_close_alert,
                        "breached": mon.breached,
                        "unrealized_pnl_pct": mon.unrealized_pnl_pct,
                    }
                )
        except Exception:
            continue
    return {"alerts": alerts}


@router.post("/pre-trade/analyze")
def pre_trade_analyze(trade: OptionTradeCreate):
    try:
        return options_pretrade_service.analyze_pretrade(trade).model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/parse-text")
def parse_text(req: ParseTextRequest):
    return options_image_parser_service.parse_text_to_draft(req.text, req.broker)


@router.post("/parse-image")
async def parse_image(
    file: UploadFile = File(...),
    broker: str | None = Form(None),
):
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=422, detail="Upload must be an image file.")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=422, detail="Image must be under 10 MB.")
    from backend.schemas.options import Broker

    b = Broker(broker) if broker else None
    result, err = options_image_parser_service.parse_image(data, b)
    if err:
        raise HTTPException(status_code=422, detail=err)
    return result


@router.post("/trades")
def create_trade(trade: OptionTradeCreate, db=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    metrics = options_metrics_service.compute_metrics(trade)
    advisory = options_advisory_service.build_advisory(
        trade.strategy_type.value, metrics, trade.ticker
    )
    trade_row, leg_rows = options_metrics_service.trade_to_db_payload(trade, metrics, advisory)
    saved = db.create_options_trade(user.id, trade_row, leg_rows)
    if not saved:
        raise HTTPException(status_code=500, detail="Failed to save trade.")
    return saved


@router.get("/trades")
def list_trades(
    status: str | None = Query(None, pattern="^(open|closed|assigned|expired)$"),
    ticker: str | None = None,
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    return {"trades": db.list_options_trades(user.id, status=status, ticker=ticker)}


@router.get("/trades/{trade_id}")
def get_trade(trade_id: int, db=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    trade = db.get_options_trade(user.id, trade_id)
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")
    return trade


@router.patch("/trades/{trade_id}")
def update_trade(
    trade_id: int,
    body: OptionTradeUpdate,
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    existing = db.get_options_trade(user.id, trade_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Trade not found.")
    if existing["status"] != "open":
        raise HTTPException(status_code=422, detail="Only open trades can be edited.")

    merged = OptionTradeCreate(
        strategy_type=body.strategy_type or StrategyType(existing["strategy_type"]),
        ticker=existing["ticker"],
        legs=body.legs
        or [LegInput(**leg) for leg in existing["legs"]],
        contracts=body.contracts or existing["contracts"],
        executed_at=body.executed_at or datetime.fromisoformat(existing["executed_at"]),
        expiration_date=body.expiration_date
        or datetime.fromisoformat(existing["expiration_date"]).date(),
        net_credit_debit=body.net_credit_debit if body.net_credit_debit is not None else existing["net_credit_debit"],
        collateral_override=body.collateral_override if body.collateral_override is not None else existing.get("collateral_override"),
        broker=body.broker,
        notes=body.notes if body.notes is not None else existing.get("notes"),
    )
    metrics = options_metrics_service.compute_metrics(merged)
    advisory = options_advisory_service.build_advisory(
        merged.strategy_type.value, metrics, merged.ticker
    )
    trade_row, leg_rows = options_metrics_service.trade_to_db_payload(merged, metrics, advisory)
    trade_row.pop("status", None)
    try:
        updated = db.update_options_trade(user.id, trade_id, trade_row, leg_rows)
    except ValueError as exc:  # RollGuardError from a linked covered call
        raise HTTPException(status_code=422, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update trade.")
    return updated


@router.patch("/trades/{trade_id}/close")
def close_trade(
    trade_id: int,
    body: OptionTradeClose,
    db=Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    existing = db.get_options_trade(user.id, trade_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Trade not found.")
    if existing["status"] != "open":
        raise HTTPException(status_code=422, detail="Trade is not open.")

    is_short = existing.get("metrics", {}).get("is_short_premium", existing["net_credit_debit"] > 0)
    pnl = options_metrics_service.compute_close_pnl(
        existing["net_credit_debit"],
        body.close_net_per_contract,
        existing["contracts"],
        is_short,
        body.assigned,
    )
    close_data = {
        "status": "assigned" if body.assigned else "closed",
        "closed_at": body.closed_at,
        "close_net_per_contract": body.close_net_per_contract,
        "realized_pnl": pnl,
    }
    updated = db.close_options_trade(user.id, trade_id, close_data)
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to close trade.")
    return updated


@router.delete("/trades/{trade_id}")
def delete_trade(trade_id: int, db=Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    try:
        deleted = db.delete_options_trade(user.id, trade_id)
    except ValueError as exc:  # RollGuardError from a roll chain
        raise HTTPException(status_code=409, detail=str(exc))
    if not deleted:
        raise HTTPException(status_code=404, detail="Trade not found.")
    return {"deleted": True, "id": trade_id}
