"""One-time conversion of legacy category parents into colored tags."""
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, utc_now
from app.core.audit import record
from app.budget.models import AnnualBudget, BudgetItem, BudgetTag, BudgetItemTag, MonthlyAllocation
from app.budget.service import snapshot
from app.distribution.models import Distribution


class FlatBudgetMigration(Base):
    __tablename__ = "flat_budget_migrations"
    budget_id: Mapped[str] = mapped_column(primary_key=True)


def flatten_budgets(db):
    for budget in db.scalars(select(AnnualBudget)):
        if db.get(FlatBudgetMigration, budget.id):
            continue
        before = snapshot(db, budget).model_dump_json()
        items = list(db.scalars(select(BudgetItem).where(
            BudgetItem.budget_id == budget.id, BudgetItem.deleted_at.is_(None),
        ).order_by(BudgetItem.sort_order, BudgetItem.id)))
        ordered = []
        for root in [item for item in items if item.parent_id is None]:
            children = [item for item in items if item.parent_id == root.id]
            has_months = db.scalar(select(MonthlyAllocation.id).where(MonthlyAllocation.item_id == root.id).limit(1))
            if not children and (root.amount is not None or has_months):
                ordered.append(root)
                continue
            tag = db.scalar(select(BudgetTag).where(BudgetTag.budget_id == budget.id, BudgetTag.name == root.name))
            if not tag:
                tag = BudgetTag(budget_id=budget.id, name=root.name, color=root.color, legacy_parent_id=root.id)
                db.add(tag)
                db.flush()
            for child in children:
                child.parent_id = None
                db.add(BudgetItemTag(item_id=child.id, tag_id=tag.id))
                ordered.append(child)
            # Preserve any unallocated parent cap and direct historical distribution references.
            gap = max(Decimal(0), root.amount - sum((item.amount or Decimal(0) for item in children), Decimal(0))) if root.amount is not None else Decimal(0)
            linked = db.scalar(select(Distribution.consumption_id).where(Distribution.item_id == root.id).limit(1))
            if gap or linked or has_months:
                root.amount = gap
                root.name = root.name[:110] + ("（未细分）" if gap else "（历史归属）")
                if not gap:
                    root.active = False
                db.add(BudgetItemTag(item_id=root.id, tag_id=tag.id))
                ordered.append(root)
            else:
                root.deleted_at = utc_now()
        names = set()
        for index, item in enumerate(ordered):
            original = item.name
            suffix = 2
            while item.name in names:
                item.name = f"{original[:110]} ({suffix})"
                suffix += 1
            names.add(item.name)
            item.sort_order = index
        budget.version += 1
        db.add(FlatBudgetMigration(budget_id=budget.id))
        db.flush()
        record(db, budget.organization_id, budget.created_by, budget.id, "budget.migrate_flat_tags",
               before=before, after=snapshot(db, budget).model_dump_json())
    db.commit()
