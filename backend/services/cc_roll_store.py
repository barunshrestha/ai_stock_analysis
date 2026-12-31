"""Persistence for covered-call positions, roll chains, alerts, and roll profiles.

Each public method runs in one transaction and only touches rows owned by `user_id`.
Journal premiums are per share even though their columns say "per contract".
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import UTC, date, datetime

from sqlalchemy.exc import IntegrityError

from backend.schemas.options import OptionTradeCreate
from backend.services import cc_roll_math as m
from backend.services import cc_roll_service, options_advisory_service, options_metrics_service
from database import (
    CcAccount,
    CcChainLink,
    CcHolding,
    CcReviewAlert,
    CcRollChain,
    CcRollProfile,
    OptionsLeg,
    OptionsTrade,
    RollGuardError,
)


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day)


def _link_for(session, trade_id: int) -> CcChainLink | None:
    return session.query(CcChainLink).filter(CcChainLink.trade_id == trade_id).first()


def _lock_holding(session, holding_id: int) -> CcHolding:
    return session.query(CcHolding).filter(CcHolding.id == holding_id).with_for_update().one()


def _open_contracts(session, holding_id: int, exclude_trade_id: int | None = None) -> int:
    query = (
        session.query(OptionsTrade.contracts)
        .join(CcChainLink, CcChainLink.trade_id == OptionsTrade.id)
        .join(CcRollChain, CcRollChain.id == CcChainLink.chain_id)
        .filter(CcRollChain.holding_id == holding_id, OptionsTrade.status == "open")
    )
    if exclude_trade_id is not None:
        query = query.filter(OptionsTrade.id != exclude_trade_id)
    return sum(row[0] for row in query.all())


def _require_coverage(session, holding: CcHolding, contracts: int, exclude_trade_id: int | None = None) -> None:
    total = _open_contracts(session, holding.id, exclude_trade_id) + contracts
    limit = m.max_contracts(holding.shares_owned)
    if total > limit:
        raise RollGuardError(
            f"{holding.shares_owned:g} {holding.symbol} shares in this account cover {limit} "
            f"contract{'' if limit == 1 else 's'}, but this would make {total} open."
        )


def _chain_length(session, chain_id: int) -> int:
    return session.query(CcChainLink).filter(CcChainLink.chain_id == chain_id).count()


def _is_single_short_call(legs) -> bool:
    get = (lambda leg, k: leg[k]) if legs and isinstance(legs[0], dict) else getattr
    return len(legs) == 1 and get(legs[0], "option_type") == "call" and get(legs[0], "side") == "sell_to_open"


def guard_trade_update(session, trade: OptionsTrade, trade_data: dict, legs: list[dict] | None) -> None:
    """Keep journal edits consistent with a linked covered-call position."""
    link = _link_for(session, trade.id)
    if link is None:
        return
    if trade_data.get("strategy_type", trade.strategy_type) != "covered_call" or (
        legs is not None and not _is_single_short_call(legs)
    ):
        raise RollGuardError("This trade is linked to the roll analyzer and must stay a single covered call.")
    if trade_data.get("net_credit_debit", trade.net_credit_debit) <= 0:
        raise RollGuardError("A linked covered call needs a premium greater than zero.")
    contracts = trade_data.get("contracts", trade.contracts)
    if contracts != trade.contracts and _chain_length(session, link.chain_id) > 1:
        raise RollGuardError("Contracts cannot change after a roll has been recorded.")
    chain = session.get(CcRollChain, link.chain_id)
    _require_coverage(session, _lock_holding(session, chain.holding_id), contracts, trade.id)


def guard_trade_delete(session, trade: OptionsTrade) -> None:
    link = _link_for(session, trade.id)
    if link is None:
        return
    if _chain_length(session, link.chain_id) > 1:
        raise RollGuardError("This trade is part of a roll chain and cannot be deleted.")
    session.delete(session.get(CcRollChain, link.chain_id))
    session.flush()


def _insert_trade(session, user_id: str, symbol: str, call: dict, contracts: int, broker: str | None = None) -> OptionsTrade:
    trade_in = OptionTradeCreate(
        strategy_type="covered_call",
        ticker=symbol,
        legs=[{"leg_index": 1, "option_type": "call", "side": "sell_to_open",
               "strike": call["strike"], "premium_per_contract": call["premium"]}],
        contracts=contracts,
        executed_at=_midnight(call["open_date"]),
        expiration_date=call["expiration"],
        net_credit_debit=call["premium"],
        broker=broker,
    )
    metrics = options_metrics_service.compute_metrics(trade_in)
    advisory = options_advisory_service.build_advisory("covered_call", metrics, symbol)
    row, legs = options_metrics_service.trade_to_db_payload(trade_in, metrics, advisory)
    trade = OptionsTrade(**row, user_id=user_id)
    session.add(trade)
    session.flush()
    for leg in legs:
        session.add(OptionsLeg(trade_id=trade.id, **leg))
    session.flush()
    return trade


def _trade_view(trade: OptionsTrade) -> dict:
    return {
        "trade_id": trade.id,
        "symbol": trade.ticker,
        "status": trade.status,
        "strike": trade.legs[0].strike if trade.legs else None,
        "expiration": trade.expiration_date.date().isoformat(),
        "contracts": trade.contracts,
        "premium": trade.net_credit_debit,
        "open_date": trade.executed_at.date().isoformat(),
    }


def _chain_rows(session, chain_id: int):
    return (
        session.query(CcChainLink, OptionsTrade)
        .join(OptionsTrade, OptionsTrade.id == CcChainLink.trade_id)
        .filter(CcChainLink.chain_id == chain_id)
        .order_by(CcChainLink.sequence)
        .all()
    )


def _chain_totals(rows) -> tuple[float, list[dict]]:
    premiums = buybacks = fees = 0.0
    links = []
    for link, trade in rows:
        covered = m.shares_covered(trade.contracts)
        premiums += trade.net_credit_debit * covered
        buyback = trade.close_net_per_contract if trade.status == "closed" else None
        buybacks += (buyback or 0.0) * covered
        fees += (link.open_fees or 0.0) + (link.close_fees or 0.0)
        links.append({
            **_trade_view(trade),
            "sequence": link.sequence,
            "buyback": buyback,
            "closed_date": trade.closed_at.date().isoformat() if trade.closed_at else None,
            "open_fees": link.open_fees or 0.0,
            "close_fees": link.close_fees or 0.0,
            "cumulative_premium": round(m.cumulative_premium(premiums, buybacks, fees), 2),
        })
    return round(m.cumulative_premium(premiums, buybacks, fees), 2), links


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
        row = (
            session.query(CcChainLink, CcRollChain, OptionsTrade)
            .join(CcRollChain, CcRollChain.id == CcChainLink.chain_id)
            .join(OptionsTrade, OptionsTrade.id == CcChainLink.trade_id)
            .filter(CcRollChain.user_id == user_id, CcChainLink.trade_id == trade_id)
            .first()
        )
        if row is None:
            raise NotFound("Position not found.")
        return row

    def _view(self, session, link: CcChainLink, chain: CcRollChain, trade: OptionsTrade) -> dict:
        holding = session.get(CcHolding, chain.holding_id)
        account = session.get(CcAccount, holding.account_id)
        cumulative, links = _chain_totals(_chain_rows(session, chain.id))
        return {
            **_trade_view(trade),
            "chain_id": chain.id,
            "account_id": account.id,
            "account_name": account.name,
            "account_type": account.account_type,
            "shares_owned": holding.shares_owned,
            "cost_basis": holding.cost_basis,
            "goal": chain.goal,
            "open_fees": link.open_fees or 0.0,
            "roll_count": len(links) - 1,
            "cumulative_premium": cumulative,
            "adjusted_breakeven": round(m.adjusted_breakeven(holding.cost_basis, cumulative, trade.contracts), 2),
            "open_contracts_on_holding": _open_contracts(session, holding.id),
            "max_contracts": m.max_contracts(holding.shares_owned),
        }

    def list_positions(self, user_id: str) -> dict:
        with self._tx() as session:
            rows = (
                session.query(CcChainLink, CcRollChain, OptionsTrade)
                .join(CcRollChain, CcRollChain.id == CcChainLink.chain_id)
                .join(OptionsTrade, OptionsTrade.id == CcChainLink.trade_id)
                .filter(CcRollChain.user_id == user_id, OptionsTrade.status == "open")
                .order_by(OptionsTrade.expiration_date)
                .all()
            )
            linked = {trade.id for _, _, trade in rows}
            unlinked = (
                session.query(OptionsTrade)
                .filter(OptionsTrade.user_id == user_id, OptionsTrade.status == "open",
                        OptionsTrade.strategy_type == "covered_call")
                .order_by(OptionsTrade.expiration_date)
                .all()
            )
            accounts = session.query(CcAccount).filter(CcAccount.user_id == user_id).order_by(CcAccount.name).all()
            holdings = session.query(CcHolding).filter(CcHolding.user_id == user_id).all()
            return {
                "positions": [self._view(session, *row) for row in rows],
                "unlinked": [
                    _trade_view(t) for t in unlinked
                    if t.id not in linked and t.net_credit_debit > 0 and _is_single_short_call(t.legs)
                ],
                "accounts": [
                    {
                        "id": a.id, "name": a.name, "account_type": a.account_type,
                        "holdings": [
                            {"symbol": h.symbol, "shares_owned": h.shares_owned, "cost_basis": h.cost_basis}
                            for h in holdings if h.account_id == a.id
                        ],
                    }
                    for a in accounts
                ],
            }

    def get_position(self, user_id: str, trade_id: int) -> dict:
        with self._tx() as session:
            return self._view(session, *self._owned(session, user_id, trade_id))

    def get_chain(self, user_id: str, trade_id: int) -> dict:
        with self._tx() as session:
            _, chain, _ = self._owned(session, user_id, trade_id)
            cumulative, links = _chain_totals(_chain_rows(session, chain.id))
            return {"chain_id": chain.id, "roll_count": len(links) - 1,
                    "cumulative_premium": cumulative, "links": links}

    def _upsert_holding(self, session, user_id: str, symbol: str, data: dict) -> CcHolding:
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
        holding = (
            session.query(CcHolding)
            .filter(CcHolding.account_id == account.id, CcHolding.symbol == symbol)
            .with_for_update()
            .first()
        )
        if holding is None:
            holding = CcHolding(user_id=user_id, account_id=account.id, symbol=symbol)
            session.add(holding)
        holding.shares_owned = data["shares_owned"]
        holding.cost_basis = data["cost_basis"]
        session.flush()
        return holding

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
                if (trade.status != "open" or trade.strategy_type != "covered_call"
                        or trade.net_credit_debit <= 0 or not _is_single_short_call(trade.legs)):
                    raise ValueError("Only an open covered call with a premium received can be linked.")
                if _link_for(session, trade.id):
                    raise Conflict("This trade is already set up.")
            else:
                call = data["call"]
                trade = _insert_trade(session, user_id, call["symbol"], call, call["contracts"])
            holding = self._upsert_holding(session, user_id, trade.ticker, data)
            _require_coverage(session, holding, trade.contracts)
            chain = CcRollChain(user_id=user_id, holding_id=holding.id, goal=data["goal"])
            session.add(chain)
            session.flush()
            link = CcChainLink(chain_id=chain.id, trade_id=trade.id, sequence=0, open_fees=data["open_fees"])
            session.add(link)
            session.flush()
            return self._view(session, link, chain, trade)

    def update_position(self, user_id: str, trade_id: int, data: dict) -> dict:
        with self._tx() as session:
            link, chain, trade = self._owned(session, user_id, trade_id)
            holding = self._upsert_holding(session, user_id, trade.ticker, data)
            chain.holding_id = holding.id
            chain.goal = data["goal"]
            link.open_fees = data["open_fees"]
            session.flush()
            _require_coverage(session, holding, 0)
            return self._view(session, link, chain, trade)

    def record_roll(self, user_id: str, trade_id: int, data: dict) -> dict:
        """Close the current call and open its replacement atomically."""
        with self._tx() as session:
            link, chain, trade = self._owned(session, user_id, trade_id)
            trade = session.query(OptionsTrade).filter(OptionsTrade.id == trade.id).with_for_update().populate_existing().one()
            if trade.status != "open":
                raise Conflict("This call is no longer open.")
            if data["roll_date"] < trade.executed_at.date():
                raise ValueError("The roll date cannot be before the call was opened.")
            if cc_roll_service.classify_roll(
                trade.legs[0].strike, trade.expiration_date.date(), data["strike"], data["expiration"]
            ) is None:
                raise ValueError("The new call must expire later, or have a higher strike on the same expiration.")
            holding = _lock_holding(session, chain.holding_id)
            _require_coverage(session, holding, trade.contracts, trade.id)

            trade.status = "closed"
            trade.closed_at = _midnight(data["roll_date"])
            trade.close_net_per_contract = data["buyback"]
            trade.realized_pnl = options_metrics_service.compute_close_pnl(
                trade.net_credit_debit, data["buyback"], trade.contracts, True
            )
            link.close_fees = data["close_fees"]
            new_trade = _insert_trade(
                session, user_id, trade.ticker,
                {"strike": data["strike"], "expiration": data["expiration"],
                 "premium": data["premium"], "open_date": data["roll_date"]},
                trade.contracts, trade.broker,
            )
            new_link = CcChainLink(chain_id=chain.id, trade_id=new_trade.id, sequence=link.sequence + 1,
                                   previous_link_id=link.id, open_fees=data["open_fees"])
            session.add(new_link)
            session.flush()
            return self._view(session, new_link, chain, new_trade)

    # ---------- Alerts ----------

    def sync_alerts(self, user_id: str, trade_id: int, active: list[dict]) -> list[dict]:
        """Store new alerts once and return the active ones the user has not dismissed."""
        with self._tx() as session:
            self._owned(session, user_id, trade_id)
            stored = {a.trigger: a for a in session.query(CcReviewAlert).filter(CcReviewAlert.trade_id == trade_id)}
            visible = []
            for item in active:
                row = stored.get(item["trigger"])
                if row is None:
                    row = CcReviewAlert(user_id=user_id, trade_id=trade_id, trigger=item["trigger"],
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
            row = session.query(CcReviewAlert).filter(
                CcReviewAlert.id == alert_id, CcReviewAlert.user_id == user_id).first()
            if row is None:
                raise NotFound("Alert not found.")
            row.dismissed_at = row.dismissed_at or _now()

    # ---------- Profiles ----------

    @staticmethod
    def _profile_view(row: CcRollProfile) -> dict:
        filters = cc_roll_service.filters_from_dict(json.loads(row.filters_json or "{}"))
        return {"id": row.id, "name": row.name, "filters": cc_roll_service.filters_to_dict(filters)}

    def _profile(self, session, user_id: str, profile_id: int) -> CcRollProfile:
        row = session.query(CcRollProfile).filter(
            CcRollProfile.id == profile_id, CcRollProfile.user_id == user_id).first()
        if row is None:
            raise NotFound("Profile not found.")
        return row

    def list_profiles(self, user_id: str) -> list[dict]:
        with self._tx() as session:
            query = session.query(CcRollProfile).filter(CcRollProfile.user_id == user_id).order_by(CcRollProfile.id)
            rows = query.all()
            if not rows:
                rows = [CcRollProfile(user_id=user_id, name=name,
                                      filters_json=json.dumps(cc_roll_service.filters_to_dict(f)))
                        for name, f in cc_roll_service.PRESET_PROFILES]
                session.add_all(rows)
                session.flush()
            return [self._profile_view(r) for r in rows]

    def create_profile(self, user_id: str, name: str, filters: dict) -> dict:
        with self._tx() as session:
            row = CcRollProfile(user_id=user_id, name=name, filters_json=json.dumps(filters))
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
