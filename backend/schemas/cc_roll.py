"""Request schemas for the covered-call roll analyzer."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

AccountType = Literal["taxable", "ira"]
Goal = Literal["keep_shares", "maximize_income", "willing_to_sell"]
Price = Annotated[float, Field(gt=0, le=1_000_000)]
Money = Annotated[float, Field(ge=0, le=1_000_000)]
Name40 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Name100 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class _In(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)


class RollFiltersIn(_In):
    max_days_added: int = Field(90, ge=0, le=730)
    max_dte: int = Field(120, ge=0, le=730)
    min_net_credit: float = Field(0.0, ge=-1000, le=1000)
    max_debit_ratio_pct: float = Field(0.0, ge=0, le=1000)
    delta_min: float = Field(0.15, ge=0, le=1)
    delta_max: float = Field(0.30, ge=0, le=1)
    min_open_interest: int = Field(200, ge=0)
    max_spread_pct: float = Field(15.0, ge=0, le=200)
    earnings_mode: Literal["exclude", "warn"] = "warn"
    min_score: float = Field(40.0, ge=0, le=100)
    allow_roll_down: bool = False
    fee_per_contract: float = Field(0.65, ge=0, le=100)


class PositionDetails(_In):
    account_name: Name100
    account_type: AccountType
    shares_owned: float = Field(..., ge=0, le=100_000_000)
    cost_basis: Money
    goal: Goal
    open_fees: Money = 0.0


class NewCall(_In):
    symbol: str = Field(..., pattern=r"^\s*[A-Za-z0-9.\-^=]{1,10}\s*$")
    strike: Price
    expiration: date
    contracts: int = Field(..., ge=1, le=100_000)
    premium: Price
    open_date: date

    @field_validator("symbol")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.strip().upper()

    @model_validator(mode="after")
    def _dates(self):
        if self.expiration < self.open_date:
            raise ValueError("Expiration must be on or after the open date.")
        return self


class PositionCreate(PositionDetails):
    trade_id: int | None = None
    call: NewCall | None = None

    @model_validator(mode="after")
    def _one_source(self):
        if (self.trade_id is None) == (self.call is None):
            raise ValueError("Provide either an existing trade or a new call.")
        return self


class AnalyzeRequest(_In):
    filters: RollFiltersIn = Field(default_factory=RollFiltersIn)
    scoring_mode: Literal["defensive", "income"] | None = None
    allow_below_cost_basis: bool = False


class RecordRoll(_In):
    roll_date: date
    buyback: Money
    strike: Price
    expiration: date
    premium: Price
    close_fees: Money = 0.0
    open_fees: Money = 0.0

    @model_validator(mode="after")
    def _dates(self):
        if self.expiration < self.roll_date:
            raise ValueError("The new expiration must be on or after the roll date.")
        return self


class RollProfileCreate(_In):
    name: Name40
    filters: RollFiltersIn


class RollProfileUpdate(_In):
    name: Name40 | None = None
    filters: RollFiltersIn | None = None
