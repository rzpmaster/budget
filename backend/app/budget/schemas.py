from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Money = Annotated[Decimal, Field(ge=0, max_digits=19, decimal_places=4)]
Currency = Literal["CNY", "USD", "JPY", "HKD", "EUR"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BudgetCreate(Input):
    year: int = Field(ge=2000, le=2200)
    name: str = Field(min_length=1, max_length=120)
    currency: Currency = "CNY"
    description: str = Field(default="", max_length=4000)


class Version(Input):
    version: int = Field(ge=1)


class BudgetUpdate(BudgetCreate, Version):
    pass


class Allocation(Input):
    month: int = Field(ge=1, le=12)
    amount: Money


class ItemFields(Input):
    name: str = Field(min_length=1, max_length=120)
    amount: Money | None = None
    icon: str = Field(default="circle", min_length=1, max_length=40)
    description: str = Field(default="", max_length=4000)
    active: bool = True


class ItemCreate(ItemFields, Version):
    allocations: list[Allocation] = Field(default_factory=list, max_length=12)
    tag_ids: list[str] = Field(default_factory=list, max_length=50)


class ItemUpdate(ItemCreate):
    allocations: list[Allocation] | None = Field(default=None, max_length=12)
    tag_ids: list[str] | None = Field(default=None, max_length=50)


class AllocationsUpdate(Version):
    allocations: list[Allocation] = Field(max_length=12)


class AllocationPreset(Version):
    mode: Literal["all", "even", "monthly"]
    month: int | None = Field(default=None, ge=1, le=12)
    monthly_amount: Money | None = None


class Correction(ItemUpdate):
    confirmed: Literal[True]
    reason: str = Field(min_length=1, max_length=1000)


class CopyBudget(BudgetCreate):
    source_version: int = Field(ge=1)


class ItemRead(ItemFields):
    color: str
    id: str
    parent_id: str | None
    sort_order: int
    effective_amount: Decimal | None
    allocations: list[Allocation]
    tags: list["TagRead"] = Field(default_factory=list)


class TagFields(Input):
    name: str = Field(min_length=1, max_length=120)
    color: str = Field(default="#416d5c", pattern=r"^#[0-9a-fA-F]{6}$")


class TagWrite(TagFields, Version):
    pass


class TagRead(TagFields):
    id: str
    group_key: str | None = None


TagGroupKey = Annotated[str, Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")]


class TagGroupWrite(Version):
    group_key: TagGroupKey


class TagGroupOrderWrite(Version):
    groups: list[TagGroupKey] = Field(min_length=1)


class TagColorChange(Input):
    id: str = Field(min_length=1)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class TagColorsWrite(Version):
    items: list[TagColorChange] = Field(min_length=1)


class BudgetRead(BudgetCreate):
    id: str
    status: Literal["draft", "locked"]
    version: int
    locked_at: datetime | None
    items: list[ItemRead]
    total: Decimal | None
    tags: list[TagRead] = Field(default_factory=list)
    group_order: list[str] = Field(default_factory=list)
