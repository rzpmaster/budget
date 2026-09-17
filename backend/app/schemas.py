from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.models import ProjectStatus, TransactionStatus, TransactionType


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str = "#d65a3a"
    icon: str = "circle"


class CategoryRead(CategoryCreate):
    model_config = ConfigDict(from_attributes=True)
    id: str
    status: str


class TransactionCreate(BaseModel):
    transaction_at: date
    merchant_name: str = Field(min_length=1, max_length=160)
    description: str = ""
    amount: Decimal = Field(gt=0)
    currency: str = "CNY"
    transaction_type: TransactionType = TransactionType.expense
    category_id: str
    budget_project_id: str | None = None
    expense_owner_type: str = "organization"


class TransactionRead(TransactionCreate):
    model_config = ConfigDict(from_attributes=True)
    id: str
    status: TransactionStatus
    source: str
    version: int
    category: CategoryRead


class TransactionUpdate(TransactionCreate):
    version: int = Field(ge=1)


class BudgetProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    amount: Decimal = Field(ge=0)
    currency: str = "CNY"
    planned_start_date: date | None = None
    planned_end_date: date | None = None
    status: ProjectStatus = ProjectStatus.active


class BudgetProjectRead(BudgetProjectCreate):
    model_config = ConfigDict(from_attributes=True)
    id: str
    version: int


class BudgetAdjustmentInput(BaseModel):
    amount: Decimal = Field(ge=0)
    reason: str = Field(min_length=1, max_length=500)
    version: int = Field(ge=1)


class MonthlyBudgetCreate(BaseModel):
    category_id: str
    base_amount: Decimal = Field(ge=0)
    currency: str = "CNY"
    effective_from_month: date
    effective_to_month: date | None = None


class MonthlyBudgetRead(MonthlyBudgetCreate):
    model_config = ConfigDict(from_attributes=True)
    id: str
    rollover_policy: str
    status: str
    category: CategoryRead


class ExecutionItem(BaseModel):
    id: str
    name: str
    budget: Decimal
    actual: Decimal
    variance: Decimal
    usage_percent: Decimal | None
    status: str
    color: str | None = None


class ExecutionOverview(BaseModel):
    month: str
    total_spending: Decimal
    pending_count: int
    monthly_budgets: list[ExecutionItem]
    projects: list[ExecutionItem]
