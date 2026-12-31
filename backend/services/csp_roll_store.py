"""Persistence for short put positions, roll chains, alerts, and roll profiles.

Each public method runs in one transaction and only touches rows owned by `user_id`.
Journal premiums are per share even though their columns say "per contract".
"""

from __future__ import annotations

import json
from contextlib import contextmanager

from sqlalchemy.exc import IntegrityError

from backend.schemas.options import OptionTradeCreate
from backend.services import csp_roll_math as m
from backend.services import csp_roll_service, options_advisory_service, options_metrics_service
from backend.services.cc_roll_store import Conflict, NotFound, _chain_totals, _midnight, _now, _trade_view
from database import (
    CcAccount,
    CspAccountCash,
    CspChainLink,
    CspReviewAlert,
    CspRollChain,
    CspRollProfile,
    OptionsLeg,
    OptionsTrade,
    RollGuardError,
)

STRATEGIES = ("cash_secured_put", "short_put")


def _link_for(session, trade_id: int) -> CspChainLink | None:
    return session.query(CspChainLink).filter(CspChainLink.trade_id == trade_id).first()


def _chain_length(session, chain_id: int) -> int:
    return session.query(CspChainLink).filter(CspChainLink.chain_id == chain_id).count()


def _is_single_short_put(legs) -> bool:
    get = (lambda leg, k: leg[k]) if legs and isinstance(legs[0], dict) else getattr
    return len(legs) == 1 and get(legs[0], "option_type") == "put" and get(legs[0], "side") == "sell_to_open"


def _linkable(trade: OptionsTrade) -> bool:
    return (trade.status == "open" and trade.strategy_type in STRATEGIES
            and trade.net_credit_debit > 0 and _is_single_short_put(trade.legs))


def guard_trade_update(session, trade: OptionsTrade, trade_data: dict, legs: list[dict] | None) -> None:
    """Keep journal edits consistent with a linked put position."""
    link = _link_for(session, trade.id)
    if link is None:
        return
    if trade_data.get("strategy_type", trade.strategy_type) not in STRATEGIES or (
        legs is not None and not _is_single_short_put(legs)
    ):
        raise RollGuardError("This trade is linked to the put roll analyzer and must stay a single short put.")
    if trade_data.get("net_credit_debit", trade.net_credit_debit) <= 0:
        raise RollGuardError("A linked put needs a premium greater than zero.")
    if trade_data.get("contracts", trade.contracts) != trade.contracts and _chain_length(session, link.chain_id) > 1:
        raise RollGuardError("Contracts cannot change after a roll has been recorded.")


def guard_trade_delete(session, trade: OptionsTrade) -> None:
    link = _link_for(session, trade.id)
    if link is None:
        return
    if _chain_length(session, link.chain_id) > 1:
        raise RollGuardError("This trade is part of a roll chain and cannot be deleted.")
    session.delete(session.get(CspRollChain, link.chain_id))
    session.flush()


def _insert_trade(session, user_id: str, symbol: str, put: dict, contracts: int,
                  strategy: str = "cash_secured_put", broker: str | None = None) -> OptionsTrade:
    trade_in = OptionTradeCreate(
        strategy_type=strategy,
        ticker=symbol,
        legs=[{"leg_index": 1, "option_type": "put", "side": "sell_to_open",
               "strike": put["strike"], "premium_per_contract": put["premium"]}],
        contracts=contracts,
        executed_at=_midnight(put["open_date"]),
        expiration_date=put["expiration"],
        net_credit_debit=put["premium"],
        broker=broker,
    )
    metrics = options_metrics_service.compute_metrics(trade_in)
    advisory = options_advisory_service.build_advisory(strategy, metrics, symbol)
    row, legs = options_metrics_service.trade_to_db_payload(trade_in, metrics, advisory)
    trade = OptionsTrade(**row, user_id=user_id)
    session.add(trade)
    session.flush()
    for leg in legs:
        session.add(OptionsLeg(trade_id=trade.id, **leg))
    session.flush()
    return trade


def _totals(session, chain_id: int) -> tuple[float, list[dict], int]:
    rows = (
        session.query(CspChainLink, OptionsTrade)
        .join(OptionsTrade, OptionsTrade.id == CspChainLink.trade_id)
        .filter(CspChainLink.chain_id == chain_id)
        .order_by(CspChainLink.sequence)
        .all()
    )
    cumulative, links = _chain_totals(rows)
    for (link, _), view in zip(rows, links):
        view["roll_kind"] = link.roll_kind
    defensive = sum(1 for link, _ in rows if link.roll_kind == csp_roll_service.DEFENSIVE)
    return cumulative, links, defensive


def _collateral(trade: OptionsTrade) -> float:
    return m.cash_secured(trade.legs[0].strike, trade.contracts) if trade.legs else 0.0


def _open_in_account(session, account_id: int) -> list[OptionsTrade]:
    return (
        session.query(OptionsTrade)
        .join(CspChainLink, CspChainLink.trade_id == OptionsTrade.id)
        .join(CspRollChain, CspRollChain.id == CspChainLink.chain_id)
        .filter(CspRollChain.account_id == account_id, OptionsTrade.status == "open")
        .all()
    )


def _cash_row(session, account_id: int, lock: bool = False) -> CspAccountCash | None:
    query = session.query(CspAccountCash).filter(CspAccountCash.account_id == account_id)
    return (query.with_for_update() if lock else query).first()


def _cash_view(cash: CspAccountCash | None) -> dict:
    return {
        "cash_available": round(cash.cash_available, 2) if cash else 0.0,
        "account_value": cash.account_value if cash else None,
        "cash_updated_at": cash.updated_at.isoformat() + "Z" if cash and cash.updated_at else None,
    }


def _joined(session, user_id: str):
    return (
        session.query(CspChainLink, CspRollChain, OptionsTrade)
        .join(CspRollChain, CspRollChain.id == CspChainLink.chain_id)
        .join(OptionsTrade, OptionsTrade.id == CspChainLink.trade_id)
        .filter(CspRollChain.user_id == user_id)
    )


class RollStore:
    def __init__(self, db):
        self.db = db

    @contextmanager
    def _tx(self):
        session = self.db.get_session()
        try:
            yield session
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise Conflict("That record already exists or was just changed. Refresh and try again.") from exc
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ---------- Positions ----------

    def _owned(self, session, user_id: str, trade_id: int):
        row = _joined(session, user_id).filter(CspChainLink.trade_id == trade_id).first()
        if row is None:
            raise NotFound("Position not found.")
        return row

    def _view(self, session, link: CspChainLink, chain: CspRollChain, trade: OptionsTrade) -> dict:
        account = session.get(CcAccount, chain.account_id)
        cumulative, links, defensive = _totals(session, chain.id)
        others = [t for t in _open_in_account(session, account.id) if t.id != trade.id]
        view = _trade_view(trade)
        return {
            **view,
            "chain_id": chain.id,
            "account_id": account.id,
            "account_name": account.name,
            "account_type": account.account_type,
            **_cash_view(_cash_row(session, account.id)),
            "wants_to_own": chain.wants_to_own,
            "max_purchase_price": chain.max_purchase_price,
            "open_fees": link.open_fees or 0.0,
            "roll_count": len(links) - 1,
            "defensive_roll_count": defensive,
            "cumulative_premium": cumulative,
            "cash_secured": round(_collateral(trade), 2),
            "effective_cost": round(m.effective_cost(view["strike"], cumulative, trade.contracts), 2),
            "other_collateral": round(sum(_collateral(t) for t in others), 2),
            "other_symbol_collateral": round(sum(_collateral(t) for t in others if t.ticker == trade.ticker), 2),
        }

    def list_positions(self, user_id: str) -> dict:
        with self._tx() as session:
            rows = (_joined(session, user_id).filter(OptionsTrade.status == "open")
                    .order_by(OptionsTrade.expiration_date).all())
            linked = {trade.id for _, _, trade in rows}
            unlinked = (
                session.query(OptionsTrade)
                .filter(OptionsTrade.user_id == user_id, OptionsTrade.status == "open",
                        OptionsTrade.strategy_type.in_(STRATEGIES))
                .order_by(OptionsTrade.expiration_date)
                .all()
            )
            accounts = session.query(CcAccount).filter(CcAccount.user_id == user_id).order_by(CcAccount.name).all()
            return {
                "positions": [self._view(session, *row) for row in rows],
                "unlinked": [_trade_view(t) for t in unlinked if t.id not in linked and _linkable(t)],
                "accounts": [
                    {"id": a.id, "name": a.name, "account_type": a.account_type,
                     **_cash_view(_cash_row(session, a.id))}
                    for a in accounts
                ],
            }

    def get_position(self, user_id: str, trade_id: int) -> dict:
        with self._tx() as session:
            return self._view(session, *self._owned(session, user_id, trade_id))

    def get_chain(self, user_id: str, trade_id: int) -> dict:
        with self._tx() as session:
            _, chain, _ = self._owned(session, user_id, trade_id)
            cumulative, links, defensive = _totals(session, chain.id)
            return {"chain_id": chain.id, "roll_count": len(links) - 1, "defensive_roll_count": defensive,
                    "cumulative_premium": cumulative, "links": links}

    def _upsert_account(self, session, user_id: str, data: dict) -> CcAccount:
        account = (
            session.query(CcAccount)
            .filter(CcAccount.user_id == user_id, CcAccount.name == data["account_name"])
            .first()
        )
        if account is None:
            account = CcAccount(user_id=user_id, name=data["account_name"], account_type=data["account_type"])
            session.add(account)
            session.flush()
        account.account_type = data["account_type"]
        cash = _cash_row(session, account.id, lock=True)
        if cash is None:
            cash = CspAccountCash(user_id=user_id, account_id=account.id)
            session.add(cash)
        cash.cash_available = data["cash_available"]
        cash.account_value = data.get("account_value")
        cash.updated_at = _now()
        session.flush()
        return account

    def create_position(self, user_id: str, data: dict) -> dict:
        with self._tx() as session:
            if data.get("trade_id"):
                trade = (
                    session.query(OptionsTrade)
                    .filter(OptionsTrade.id == data["trade_id"], OptionsTrade.user_id == user_id)
                    .with_for_update()
                    .first()
                )
                if trade is None:
                    raise NotFound("Trade not found.")
                if not _linkable(trade):
                    raise ValueError("Only an open short put with a premium received can be linked.")
                if _link_for(session, trade.id):
                    raise Conflict("This trade is already set up.")
            else:
                put = data["put"]
                trade = _insert_trade(session, user_id, put["symbol"], put, put["contracts"])
            account = self._upsert_account(session, user_id, data)
            chain = CspRollChain(user_id=user_id, account_id=account.id, wants_to_own=data["wants_to_own"],
                                 max_purchase_price=data.get("max_purchase_price"))
            session.add(chain)
            session.flush()
            link = CspChainLink(chain_id=chain.id, trade_id=trade.id, sequence=0, open_fees=data["open_fees"])
            session.add(link)
            session.flush()
            return self._view(session, link, chain, trade)

    def update_position(self, user_id: str, trade_id: int, data: dict) -> dict:
        with self._tx() as session:
            link, chain, trade = self._owned(session, user_id, trade_id)
            chain.account_id = self._upsert_account(session, user_id, data).id
            chain.wants_to_own = data["wants_to_own"]
            chain.max_purchase_price = data.get("max_purchase_price")
            link.open_fees = data["open_fees"]
            session.flush()
            return self._view(session, link, chain, trade)

    def record_roll(self, user_id: str, trade_id: int, data: dict) -> dict:
        """Close the current put, open its replacement, and update free cash atomically."""
        with self._tx() as session:
            link, chain, trade = self._owned(session, user_id, trade_id)
            trade = session.query(OptionsTrade).filter(OptionsTrade.id == trade.id).with_for_update().populate_existing().one()
            if trade.status != "open":
                raise Conflict("This put is no longer open.")
            if data["roll_date"] < trade.executed_at.date():
                raise ValueError("The roll date cannot be before the put was opened.")
            old_strike, old_n = trade.legs[0].strike, trade.contracts
            new_n = data.get("contracts") or old_n
            if new_n > old_n:
                raise ValueError("A roll must keep the same number of contracts or fewer.")
            roll_type = csp_roll_service.classify_roll(
                old_strike, trade.expiration_date.date(), data["strike"], data["expiration"])
            if roll_type is None:
                raise ValueError("The new put must expire later, or have a lower strike on the same expiration.")
            if roll_type == csp_roll_service.ROLL_UP_OUT and data["roll_kind"] != csp_roll_service.INCOME:
                raise ValueError("Only an income roll can raise the strike.")

            trade.status = "closed"
            trade.closed_at = _midnight(data["roll_date"])
            trade.close_net_per_contract = data["buyback"]
            trade.realized_pnl = options_metrics_service.compute_close_pnl(
                trade.net_credit_debit, data["buyback"], old_n, True
            )
            link.close_fees = data["close_fees"]
            new_trade = _insert_trade(
                session, user_id, trade.ticker,
                {"strike": data["strike"], "expiration": data["expiration"],
                 "premium": data["premium"], "open_date": data["roll_date"]},
                new_n, trade.strategy_type, trade.broker,
            )
            new_link = CspChainLink(chain_id=chain.id, trade_id=new_trade.id, sequence=link.sequence + 1,
                                    previous_link_id=link.id, roll_kind=data["roll_kind"],
                                    open_fees=data["open_fees"])
            session.add(new_link)

            cash = _cash_row(session, chain.account_id, lock=True)
            if cash is not None:
                change = m.cash_freed(old_strike, data["strike"], old_n, new_n) + m.net_credit_after_fees(
                    data["premium"], data["buyback"], old_n, new_n, data["close_fees"] + data["open_fees"])
                cash.cash_available = max(round(cash.cash_available + change, 2), 0.0)
                cash.updated_at = _now()
            session.flush()
            return self._view(session, new_link, chain, new_trade)

    # ---------- Alerts ----------

    def sync_alerts(self, user_id: str, trade_id: int, active: list[dict]) -> list[dict]:
        """Store new alerts once and return the active ones the user has not dismissed."""
        with self._tx() as session:
            self._owned(session, user_id, trade_id)
            stored = {a.trigger: a for a in session.query(CspReviewAlert).filter(CspReviewAlert.trade_id == trade_id)}
            visible = []
            for item in active:
                row = stored.get(item["trigger"])
                if row is None:
                    row = CspReviewAlert(user_id=user_id, trade_id=trade_id, trigger=item["trigger"],
                                         label=item["label"], reason=item["reason"], first_seen_at=_now())
                    session.add(row)
                    session.flush()
                if row.dismissed_at is None:
                    row.reason = item["reason"]
                    visible.append({**item, "id": row.id, "trade_id": trade_id,
                                    "first_seen_at": row.first_seen_at.isoformat() + "Z"})
            return visible

    def dismiss_alert(self, user_id: str, alert_id: int) -> None:
        with self._tx() as session:
            row = session.query(CspReviewAlert).filter(
                CspReviewAlert.id == alert_id, CspReviewAlert.user_id == user_id).first()
            if row is None:
                raise NotFound("Alert not found.")
            row.dismissed_at = row.dismissed_at or _now()

    # ---------- Profiles ----------

    @staticmethod
    def _profile_view(row: CspRollProfile) -> dict:
        filters = csp_roll_service.filters_from_dict(json.loads(row.filters_json or "{}"))
        return {"id": row.id, "name": row.name, "filters": csp_roll_service.filters_to_dict(filters)}

    def _profile(self, session, user_id: str, profile_id: int) -> CspRollProfile:
        row = session.query(CspRollProfile).filter(
            CspRollProfile.id == profile_id, CspRollProfile.user_id == user_id).first()
        if row is None:
            raise NotFound("Profile not found.")
        return row

    def list_profiles(self, user_id: str) -> list[dict]:
        with self._tx() as session:
            query = session.query(CspRollProfile).filter(CspRollProfile.user_id == user_id).order_by(CspRollProfile.id)
            rows = query.all()
            if not rows:
                rows = [CspRollProfile(user_id=user_id, name=name,
                                       filters_json=json.dumps(csp_roll_service.filters_to_dict(f)))
                        for name, f in csp_roll_service.PRESET_PROFILES]
                session.add_all(rows)
                session.flush()
            return [self._profile_view(r) for r in rows]

    def create_profile(self, user_id: str, name: str, filters: dict) -> dict:
        with self._tx() as session:
            row = CspRollProfile(user_id=user_id, name=name, filters_json=json.dumps(filters))
            session.add(row)
            session.flush()
            return self._profile_view(row)

    def update_profile(self, user_id: str, profile_id: int, name: str | None, filters: dict | None) -> dict:
        with self._tx() as session:
            row = self._profile(session, user_id, profile_id)
            if name is not None:
                row.name = name
            if filters is not None:
                row.filters_json = json.dumps(filters)
            session.flush()
            return self._profile_view(row)

    def delete_profile(self, user_id: str, profile_id: int) -> None:
        with self._tx() as session:
            session.delete(self._profile(session, user_id, profile_id))
