from __future__ import annotations

import enum
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def uuid_str() -> str:
    return str(uuid.uuid4())


def utc_now() -> datetime:
    return datetime.now(UTC)


class TransactionType(str, enum.Enum):
    expense = "expense"
    refund = "refund"
    fee = "fee"
    interest = "interest"
    repayment = "repayment"
    transfer = "transfer"


class TransactionStatus(str, enum.Enum):
    pending = "pending"
    confirmed = "confirmed"
    ignored = "ignored"


class ProjectStatus(str, enum.Enum):
    draft = "draft"
    active = "active"
    completed = "completed"
    archived = "archived"


class PlanStatus(str, enum.Enum):
    draft = "draft"
    active = "active"
    archived = "archived"


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    name: Mapped[str] = mapped_column(String(120))
    default_currency: Mapped[str] = mapped_column(String(3), default="CNY")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    entity_id: Mapped[str] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(40))
    before_json: Mapped[str] = mapped_column(Text, default="{}")
    after_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    color: Mapped[str] = mapped_column(String(16), default="#d65a3a")
    icon: Mapped[str] = mapped_column(String(32), default="circle")
    status: Mapped[str] = mapped_column(String(16), default="active")


class AnnualPlan(Base):
    __tablename__ = "annual_plans"
    __table_args__ = (UniqueConstraint("organization_id", "year"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    year: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))
    currency: Mapped[str] = mapped_column(String(3), default="CNY")
    status: Mapped[PlanStatus] = mapped_column(Enum(PlanStatus), default=PlanStatus.draft)
    description: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(default=1)

    items: Mapped[list[PlanItem]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="PlanItem.sort_order"
    )


class PlanItem(Base):
    __tablename__ = "plan_items"
    __table_args__ = (UniqueConstraint("annual_plan_id", "parent_id", "name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    annual_plan_id: Mapped[str] = mapped_column(ForeignKey("annual_plans.id"), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("plan_items.id"), nullable=True, index=True)
    category_id: Mapped[str | None] = mapped_column(ForeignKey("categories.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(19, 4), default=0)
    color: Mapped[str] = mapped_column(String(16), default="#395f6b")
    icon: Mapped[str] = mapped_column(String(32), default="circle")
    description: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="active")
    version: Mapped[int] = mapped_column(default=1)

    plan: Mapped[AnnualPlan] = relationship(back_populates="items")
    parent: Mapped[PlanItem | None] = relationship(remote_side="PlanItem.id", back_populates="children")
    children: Mapped[list[PlanItem]] = relationship(back_populates="parent", order_by="PlanItem.sort_order")
    allocations: Mapped[list[MonthlyAllocation]] = relationship(back_populates="plan_item", cascade="all, delete-orphan")


class MonthlyAllocation(Base):
    __tablename__ = "monthly_allocations"
    __table_args__ = (UniqueConstraint("plan_item_id", "month"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    plan_item_id: Mapped[str] = mapped_column(ForeignKey("plan_items.id"), index=True)
    month: Mapped[int] = mapped_column(Integer)
    amount: Mapped[Decimal] = mapped_column(Numeric(19, 4), default=0)
    version: Mapped[int] = mapped_column(default=1)

    plan_item: Mapped[PlanItem] = relationship(back_populates="allocations")


class BudgetProject(Base):
    __tablename__ = "budget_projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[Decimal] = mapped_column(Numeric(19, 4))
    currency: Mapped[str] = mapped_column(String(3), default="CNY")
    planned_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    planned_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[ProjectStatus] = mapped_column(Enum(ProjectStatus), default=ProjectStatus.active)
    version: Mapped[int] = mapped_column(default=1)

    transactions: Mapped[list[Transaction]] = relationship(back_populates="budget_project")


class MonthlyBudgetRule(Base):
    __tablename__ = "monthly_budget_rules"
    __table_args__ = (UniqueConstraint("organization_id", "category_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"), index=True)
    base_amount: Mapped[Decimal] = mapped_column(Numeric(19, 4))
    currency: Mapped[str] = mapped_column(String(3), default="CNY")
    effective_from_month: Mapped[date] = mapped_column(Date)
    effective_to_month: Mapped[date | None] = mapped_column(Date, nullable=True)
    rollover_policy: Mapped[str] = mapped_column(String(16), default="none")
    status: Mapped[str] = mapped_column(String(16), default="active")

    category: Mapped[Category] = relationship()


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    transaction_at: Mapped[date] = mapped_column(Date, index=True)
    merchant_name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[Decimal] = mapped_column(Numeric(19, 4))
    currency: Mapped[str] = mapped_column(String(3), default="CNY")
    transaction_type: Mapped[TransactionType] = mapped_column(Enum(TransactionType))
    status: Mapped[TransactionStatus] = mapped_column(
        Enum(TransactionStatus), default=TransactionStatus.confirmed
    )
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"), index=True)
    budget_project_id: Mapped[str | None] = mapped_column(
        ForeignKey("budget_projects.id"), nullable=True, index=True
    )
    plan_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("plan_items.id"), nullable=True, index=True
    )
    expense_owner_type: Mapped[str] = mapped_column(String(16), default="organization")
    source: Mapped[str] = mapped_column(String(16), default="manual")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(default=1)

    category: Mapped[Category] = relationship()
    budget_project: Mapped[BudgetProject | None] = relationship(back_populates="transactions")
    plan_item: Mapped[PlanItem | None] = relationship()
