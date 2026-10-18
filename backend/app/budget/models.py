from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, new_id


class AnnualBudget(Base):
    __tablename__ = "annual_budgets"
    __table_args__ = (
        UniqueConstraint("organization_id", "year"),
        CheckConstraint("status IN ('draft', 'locked')"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    year: Mapped[int]
    name: Mapped[str] = mapped_column(String(120))
    currency: Mapped[str] = mapped_column(String(3))
    description: Mapped[str] = mapped_column(String(4000), default="")
    group_order: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(16), default="draft")
    version: Mapped[int] = mapped_column(default=1)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BudgetItem(Base):
    __tablename__ = "budget_items"
    __table_args__ = (CheckConstraint("amount IS NULL OR amount >= 0"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    budget_id: Mapped[str] = mapped_column(ForeignKey("annual_budgets.id"), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("budget_items.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(19, 4))
    color: Mapped[str] = mapped_column(String(7), default="#395f6b")
    icon: Mapped[str] = mapped_column(String(40), default="circle")
    description: Mapped[str] = mapped_column(String(4000), default="")
    sort_order: Mapped[int] = mapped_column(default=0)
    active: Mapped[bool] = mapped_column(default=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MonthlyAllocation(Base):
    __tablename__ = "monthly_allocations"
    __table_args__ = (
        UniqueConstraint("item_id", "month"),
        CheckConstraint("month >= 1 AND month <= 12"),
        CheckConstraint("amount >= 0"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("budget_items.id"), index=True)
    month: Mapped[int]
    amount: Mapped[Decimal] = mapped_column(Numeric(19, 4))


class BudgetTag(Base):
    __tablename__ = "budget_tags"
    __table_args__ = (UniqueConstraint("budget_id", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    budget_id: Mapped[str] = mapped_column(ForeignKey("annual_budgets.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    color: Mapped[str] = mapped_column(String(7), default="#416d5c")
    group_key: Mapped[str | None] = mapped_column(String(32))
    legacy_parent_id: Mapped[str | None] = mapped_column(String(36), unique=True)


class BudgetItemTag(Base):
    __tablename__ = "budget_item_tags"
    item_id: Mapped[str] = mapped_column(ForeignKey("budget_items.id"), primary_key=True)
    tag_id: Mapped[str] = mapped_column(ForeignKey("budget_tags.id"), primary_key=True)
