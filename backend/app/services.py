from datetime import date
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    BudgetProject,
    MonthlyBudgetRule,
    Transaction,
    TransactionStatus,
    TransactionType,
)
from app.schemas import ExecutionItem, ExecutionOverview

EXPENSE_TYPES = (
    TransactionType.expense,
    TransactionType.fee,
    TransactionType.interest,
    TransactionType.refund,
)


def signed_amount():
    return case(
        (Transaction.transaction_type == TransactionType.refund, -Transaction.amount),
        else_=Transaction.amount,
    )


def status_for(budget: Decimal, actual: Decimal) -> tuple[Decimal | None, str]:
    if budget == 0:
        return None, "over" if actual > 0 else "idle"
    usage = (actual / budget * Decimal(100)).quantize(Decimal("0.1"))
    if usage > 100:
        return usage, "over"
    if usage >= 80:
        return usage, "warning"
    if actual == 0:
        return usage, "idle"
    return usage, "normal"


def execution_overview(db: Session, organization_id: str, year: int, month: int) -> ExecutionOverview:
    month_start = date(year, month, 1)
    month_end = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
    common = (
        Transaction.organization_id == organization_id,
        Transaction.status == TransactionStatus.confirmed,
        Transaction.deleted_at.is_(None),
        Transaction.transaction_type.in_(EXPENSE_TYPES),
    )

    total_spending = db.scalar(
        select(func.coalesce(func.sum(signed_amount()), 0)).where(
            *common,
            Transaction.transaction_at >= month_start,
            Transaction.transaction_at < month_end,
        )
    )
    pending_count = db.scalar(
        select(func.count()).select_from(Transaction).where(
            Transaction.organization_id == organization_id,
            Transaction.status == TransactionStatus.pending,
            Transaction.deleted_at.is_(None),
        )
    )

    rules = db.scalars(
        select(MonthlyBudgetRule)
        .options(selectinload(MonthlyBudgetRule.category))
        .where(
            MonthlyBudgetRule.organization_id == organization_id,
            MonthlyBudgetRule.status == "active",
            MonthlyBudgetRule.effective_from_month <= month_start,
            (MonthlyBudgetRule.effective_to_month.is_(None))
            | (MonthlyBudgetRule.effective_to_month >= month_start),
        )
    ).all()
    monthly_items: list[ExecutionItem] = []
    for rule in rules:
        actual = db.scalar(
            select(func.coalesce(func.sum(signed_amount()), 0)).where(
                *common,
                Transaction.category_id == rule.category_id,
                Transaction.transaction_at >= month_start,
                Transaction.transaction_at < month_end,
            )
        )
        usage, state = status_for(Decimal(rule.base_amount), Decimal(actual))
        monthly_items.append(
            ExecutionItem(
                id=rule.id,
                name=rule.category.name,
                budget=rule.base_amount,
                actual=actual,
                variance=rule.base_amount - actual,
                usage_percent=usage,
                status=state,
                color=rule.category.color,
            )
        )

    projects = db.scalars(
        select(BudgetProject).where(
            BudgetProject.organization_id == organization_id,
            BudgetProject.status.in_(["active", "completed"]),
        )
    ).all()
    project_items: list[ExecutionItem] = []
    for project in projects:
        actual = db.scalar(
            select(func.coalesce(func.sum(signed_amount()), 0)).where(
                *common, Transaction.budget_project_id == project.id
            )
        )
        usage, state = status_for(Decimal(project.amount), Decimal(actual))
        project_items.append(
            ExecutionItem(
                id=project.id,
                name=project.name,
                budget=project.amount,
                actual=actual,
                variance=project.amount - actual,
                usage_percent=usage,
                status=state,
            )
        )

    return ExecutionOverview(
        month=f"{year:04d}-{month:02d}",
        total_spending=total_spending,
        pending_count=pending_count or 0,
        monthly_budgets=monthly_items,
        projects=project_items,
    )

