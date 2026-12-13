"""Latest insider purchases and sales."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend.services import insider_trading_service

router = APIRouter(prefix="/api/insiders", tags=["insiders"])


@router.get("/latest")
def latest_insider_trades(
    page: int = Query(0, ge=0, le=50),
    limit: int = Query(100, ge=1, le=100),
):
    try:
        return insider_trading_service.get_latest(page, limit)
    except insider_trading_service.InsiderTradingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
