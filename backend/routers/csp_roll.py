"""Cash-secured put roll analyzer. Analysis and journaling only; no orders are placed."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException

from backend.auth import CurrentUser, get_current_user
from backend.deps import get_db
from backend.schemas.csp_roll import (
    AnalyzeRequest,
    PositionCreate,
    PositionDetails,
    RecordRoll,
    RollFiltersIn,
    RollProfileCreate,
    RollProfileUpdate,
)
from backend.services import csp_roll_service, csp_scan_service
from backend.services.csp_roll_store import Conflict, RollStore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/options/csp/roll", tags=["options"], dependencies=[Depends(get_current_user)])


def get_store(db=Depends(get_db)) -> RollStore:
    return RollStore(db)


@contextmanager
def _http_errors():
    try:
        yield
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


def _filters(raw: RollFiltersIn) -> csp_roll_service.RollFilters:
    filters = csp_roll_service.filters_from_dict(raw.model_dump())
    csp_roll_service.validate_filters(filters)
    return filters


@router.get("/positions")
def list_positions(store: RollStore = Depends(get_store), user: CurrentUser = Depends(get_current_user)):
    return store.list_positions(user.id)


@router.post("/positions")
def create_position(body: PositionCreate, store: RollStore = Depends(get_store),
                    user: CurrentUser = Depends(get_current_user)):
    with _http_errors():
        return store.create_position(user.id, body.model_dump())


@router.get("/positions/{trade_id}")
def get_position(trade_id: int, store: RollStore = Depends(get_store),
                 user: CurrentUser = Depends(get_current_user)):
    with _http_errors():
        return store.get_position(user.id, trade_id)


@router.patch("/positions/{trade_id}")
def update_position(trade_id: int, body: PositionDetails, store: RollStore = Depends(get_store),
                    user: CurrentUser = Depends(get_current_user)):
    with _http_errors():
        return store.update_position(user.id, trade_id, body.model_dump())


@router.get("/positions/{trade_id}/chain")
def get_chain(trade_id: int, store: RollStore = Depends(get_store),
              user: CurrentUser = Depends(get_current_user)):
    with _http_errors():
        return store.get_chain(user.id, trade_id)


def _scanner_profile(db, user_id: str, profile_id: int | None) -> dict:
    profiles = db.list_csp_profiles(user_id)
    if profile_id is not None:
        match = next((p for p in profiles if p["id"] == profile_id), None)
        if match is None:
            raise LookupError("Scanner profile not found.")
        return match
    match = next((p for p in profiles if p["name"] == "Balanced"), None)
    return match or {"id": None, "name": "Balanced",
                     "filters": csp_scan_service.filters_to_dict(csp_scan_service.ScanFilters())}


@router.post("/positions/{trade_id}/analyze")
def analyze(trade_id: int, body: AnalyzeRequest, db=Depends(get_db), store: RollStore = Depends(get_store),
            user: CurrentUser = Depends(get_current_user)):
    with _http_errors():
        record = store.get_position(user.id, trade_id)
        if record["status"] != "open":
            raise ValueError("Only open puts can be analyzed.")
        scanner = _scanner_profile(db, user.id, body.scanner_profile_id)
        result = csp_roll_service.analyze(
            csp_roll_service.position_from_record(record),
            _filters(body.filters),
            scan=csp_scan_service.filters_from_dict(scanner["filters"]),
            contracts=body.contracts,
        )
    result["alerts"] = _sync(store, user.id, trade_id, result["alerts"])
    return {**result, "position": record, "scanner_profile": scanner}


@router.post("/positions/{trade_id}/record")
def record_roll(trade_id: int, body: RecordRoll, store: RollStore = Depends(get_store),
                user: CurrentUser = Depends(get_current_user)):
    with _http_errors():
        return store.record_roll(user.id, trade_id, body.model_dump())


def _sync(store: RollStore, user_id: str, trade_id: int, active: list[dict]) -> list[dict]:
    try:
        return store.sync_alerts(user_id, trade_id, active)
    except Conflict:
        # A parallel request stored the same alert first.
        return store.sync_alerts(user_id, trade_id, active)


def _review(record: dict) -> list[dict] | None:
    try:
        return csp_roll_service.review(csp_roll_service.position_from_record(record))
    except Exception as exc:
        logger.warning("Review failed for %s: %s", record["symbol"], exc)
        return None


@router.get("/alerts")
def list_alerts(trade_id: int | None = None, store: RollStore = Depends(get_store),
                user: CurrentUser = Depends(get_current_user)):
    records = store.list_positions(user.id)["positions"]
    if trade_id is not None:
        records = [r for r in records if r["trade_id"] == trade_id]
    if not records:
        return {"alerts": [], "failed": []}
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_review, records))
    alerts, failed = [], []
    for record, active in zip(records, results):
        if active is None:
            failed.append(record["trade_id"])
        elif active:
            alerts.extend(_sync(store, user.id, record["trade_id"], active))
    return {"alerts": alerts, "failed": failed}


@router.post("/alerts/{alert_id}/dismiss")
def dismiss_alert(alert_id: int, store: RollStore = Depends(get_store),
                  user: CurrentUser = Depends(get_current_user)):
    with _http_errors():
        store.dismiss_alert(user.id, alert_id)
    return {"ok": True}


@router.get("/profiles")
def list_profiles(store: RollStore = Depends(get_store), user: CurrentUser = Depends(get_current_user)):
    try:
        return {"profiles": store.list_profiles(user.id)}
    except Conflict:
        return {"profiles": store.list_profiles(user.id)}


@router.post("/profiles")
def create_profile(body: RollProfileCreate, store: RollStore = Depends(get_store),
                   user: CurrentUser = Depends(get_current_user)):
    with _http_errors():
        return store.create_profile(user.id, body.name, csp_roll_service.filters_to_dict(_filters(body.filters)))


@router.patch("/profiles/{profile_id}")
def update_profile(profile_id: int, body: RollProfileUpdate, store: RollStore = Depends(get_store),
                   user: CurrentUser = Depends(get_current_user)):
    with _http_errors():
        filters = csp_roll_service.filters_to_dict(_filters(body.filters)) if body.filters else None
        return store.update_profile(user.id, profile_id, body.name, filters)


@router.delete("/profiles/{profile_id}")
def delete_profile(profile_id: int, store: RollStore = Depends(get_store),
                   user: CurrentUser = Depends(get_current_user)):
    with _http_errors():
        store.delete_profile(user.id, profile_id)
    return {"ok": True}
