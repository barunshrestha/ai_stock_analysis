"""Request schemas for the cash-secured put roll analyzer."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from backend.config import CSP_RISK_FREE_RATE
from backend.schemas import cc_roll
from backend.schemas.cc_roll import AccountType, Money, Name40, Name100, NewCall as NewPut, Price, _In

Cash = Annotated[float, Field(ge=0, le=10_000_000_000)]
RollKind = Literal["defensive", "income"]


class RollFiltersIn(_In):
    min_net_credit: float = Field(0.10, ge=0, le=1000)
    max_days_added: int = Field(60, ge=0, le=730)
    max_dte: int = Field(90, ge=0, le=730)
    min_annualized_pct: float = Field(8.0, ge=0, le=1000)
    min_open_interest: int = Field(300, ge=0, le=1_000_000)
    max_spread_pct: float = Field(15.0, ge=0, le=200)
    earnings_mode: Literal["exclude", "warn"] = "exclude"
    max_defensive_rolls: int = Field(2, ge=0, le=100)
    max_concentration_pct: float = Field(20.0, ge=0, le=100)
    min_score: float = Field(40.0, ge=0, le=100)
    allow_roll_up: bool = False
    allow_debit: bool = False
    fee_per_contract: float = Field(0.65, ge=0, le=100)
    risk_free_rate_pct: float = Field(round(CSP_RISK_FREE_RATE * 100, 4), ge=0, le=25)


class PositionDetails(_In):
    account_name: Name100
    account_type: AccountType
    cash_available: Cash
    account_value: Annotated[float, Field(gt=0, le=10_000_000_000)] | None = None
    wants_to_own: bool
    max_purchase_price: Price | None = None
    open_fees: Money = 0.0

    @model_validator(mode="after")
    def _price_needed(self):
        if self.wants_to_own and self.max_purchase_price is None:
            raise ValueError("Enter the highest price you are willing to pay for the stock.")
        return self


class PositionCreate(PositionDetails):
    trade_id: int | None = None
    put: NewPut | None = None

    @model_validator(mode="after")
    def _one_source(self):
        if (self.trade_id is None) == (self.put is None):
            raise ValueError("Provide either an existing trade or a new put.")
        return self


class AnalyzeRequest(_In):
    filters: RollFiltersIn = Field(default_factory=RollFiltersIn)
    scanner_profile_id: int | None = None
    contracts: int | None = Field(None, ge=1, le=100_000)


class RecordRoll(cc_roll.RecordRoll):
    roll_kind: RollKind
    contracts: int | None = Field(None, ge=1, le=100_000)


class RollProfileCreate(_In):
    name: Name40
    filters: RollFiltersIn


class RollProfileUpdate(_In):
    name: Name40 | None = None
    filters: RollFiltersIn | None = None
