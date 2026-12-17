from app.budget.schemas import TagRead
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from app.consumption.schemas import ConsumptionRead
from app.distribution.schemas import ExpenseLabel


class Signal(BaseModel):
    code: str
    label: str
    icon: str


class Totals(BaseModel):
    expenses: Decimal = Decimal(0)
    refunds: Decimal = Decimal(0)
    net: Decimal = Decimal(0)
    project_net: Decimal = Decimal(0)
    outside_net: Decimal = Decimal(0)
    unclassified_net: Decimal = Decimal(0)
    confirmed_count: int = 0
    pending_count: int = 0
    pending_net: Decimal = Decimal(0)


class MonthlyPoint(BaseModel):
    month: int
    planned: Decimal | None
    totals: Totals


class ExpenseTagSpending(ExpenseLabel):
    amount: Decimal
    count: int


class ItemExecution(BaseModel):
    id: str
    parent_id: str | None
    name: str
    active: bool
    color: str
    tags: list[TagRead] = []
    expense_tags: list[ExpenseTagSpending] = []
    monthly_expense_tags: list[ExpenseTagSpending] = []
    planned: Decimal | None
    actual: Decimal | None
    remaining: Decimal | None
    usage_percent: Decimal | None
    signal: Signal
    monthly_planned: Decimal | None
    monthly_actual: Decimal | None
    monthly_variance: Decimal | None
    monthly_signal: Signal
    months: list[MonthlyPoint]


class BudgetExecution(BaseModel):
    id: str
    version: int
    name: str
    status: Literal["draft", "locked"]
    planned: Decimal | None
    assigned_actual: Decimal | None
    remaining: Decimal | None
    usage_percent: Decimal | None
    signal: Signal
    over_count: int
    warning_count: int


class TagExecution(ItemExecution):
    item_count: int


class Overview(BaseModel):
    year: int
    month: int
    currency: str
    annual: Totals
    selected_month: Totals
    budget: BudgetExecution | None
    items: list[ItemExecution]
    tag_items: list[TagExecution] = []
    months: list[MonthlyPoint]


class DetailConsumption(ConsumptionRead):
    tags: list[ExpenseLabel] = []
    refunds: list[ConsumptionRead] = []


class DetailPage(BaseModel):
    items: list[DetailConsumption]
    total: int
