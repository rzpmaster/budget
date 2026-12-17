from datetime import date, time
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ConsumptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Decimal = Field(gt=0, max_digits=19, decimal_places=4)
    occurred_on: date | None = None
    occurred_time: time | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    kind: Literal["expense", "refund"] = "expense"
    merchant: str = Field(default="", max_length=160)
    description: str = Field(default="", max_length=4000)


class BudgetRecordTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_id: str = Field(min_length=1)
    budget_version: int = Field(ge=1)
    item_id: str = Field(min_length=1)


class ConsumptionCreate(ConsumptionInput):
    budget_target: BudgetRecordTarget | None = None


class ConsumptionUpdate(ConsumptionInput):
    tag_ids: list[str] | None = Field(default=None, max_length=50)
    occurred_on: date
    version: int = Field(ge=1)


class ConsumptionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    created_by: str
    occurred_on: date
    occurred_time: time | None = None
    accounting_on: date
    amount: Decimal
    currency: str
    kind: str
    merchant: str
    description: str
    status: str
    source: str
    version: int

    refunded_amount: Decimal = Decimal(0)
    net_amount: Decimal | None = None
    refund_status: str = "none"


class ConsumptionStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    status: Literal["confirmed", "ignored"]
