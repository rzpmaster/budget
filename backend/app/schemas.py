from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.models import PlanStatus, ProjectStatus, TransactionStatus, TransactionType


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
    plan_item_id: str | None = None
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


class AnnualPlanCreate(BaseModel):
    year: int = Field(ge=2000, le=2200)
    name: str = Field(min_length=1, max_length=120)
    currency: str = "CNY"
    description: str = ""
    status: PlanStatus = PlanStatus.draft


class PlanItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    total_amount: Decimal = Field(ge=0)
    parent_id: str | None = None
    category_id: str | None = None
    color: str = "#395f6b"
    icon: str = "circle"
    description: str = ""
    sort_order: int = 0


class PlanItemUpdate(PlanItemCreate):
    version: int = Field(ge=1)
    allocations: list["AllocationInput"] | None = None


class PlanItemReorderGroup(BaseModel):
    parent_id: str
    item_ids: list[str] = []


class PlanItemReorder(BaseModel):
    groups: list[PlanItemReorderGroup] = Field(min_length=1, max_length=2)


class AllocationInput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    month: int = Field(ge=1, le=12)
    amount: Decimal = Field(ge=0)


class PlanItemCreateRequest(PlanItemCreate):
    allocations: list[AllocationInput] = []


class PlanItemRead(PlanItemCreate):
    model_config = ConfigDict(from_attributes=True)
    id: str
    status: str
    version: int
    allocations: list[AllocationInput] = []


class AnnualPlanRead(AnnualPlanCreate):
    model_config = ConfigDict(from_attributes=True)
    id: str
    version: int
    items: list[PlanItemRead] = []


class PlanItemExecution(BaseModel):
    id: str
    parent_id: str | None
    name: str
    total_amount: Decimal
    actual: Decimal
    variance: Decimal
    usage_percent: Decimal | None
    status: str
    monthly_planned: Decimal | None
    monthly_actual: Decimal
    monthly_hint: str
    color: str


class AnnualPlanOverview(BaseModel):
    plan_id: str
    year: int
    name: str
    status: str
    month: int
    total_planned: Decimal
    total_actual: Decimal
    variance: Decimal
    pending_count: int
    unassigned_count: int
    items: list[PlanItemExecution]
