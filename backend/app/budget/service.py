from collections import defaultdict
from contextlib import contextmanager
from decimal import Decimal
import json
from datetime import UTC

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.budget.models import AnnualBudget, BudgetItem, MonthlyAllocation, BudgetTag, BudgetItemTag
from app.budget.schemas import Allocation, BudgetRead, ItemRead, TagRead
from app.core.audit import record
from app.identity.models import Membership, Organization


def find_budget(db: Session, organization_id: str, budget_id: str) -> AnnualBudget:
    budget = db.scalar(select(AnnualBudget).where(
        AnnualBudget.id == budget_id, AnnualBudget.organization_id == organization_id,
    ).execution_options(populate_existing=True))
    if not budget:
        raise HTTPException(404, "预算不存在")
    return budget


def items_for(db: Session, budget_id: str) -> list[BudgetItem]:
    return list(db.scalars(select(BudgetItem).where(
        BudgetItem.budget_id == budget_id, BudgetItem.deleted_at.is_(None),
    ).order_by(BudgetItem.sort_order, BudgetItem.id).execution_options(populate_existing=True)))


def find_item(db: Session, budget: AnnualBudget, item_id: str) -> BudgetItem:
    item = db.scalar(select(BudgetItem).where(
        BudgetItem.id == item_id, BudgetItem.budget_id == budget.id,
        BudgetItem.deleted_at.is_(None),
    ))
    if not item:
        raise HTTPException(404, "预算项目不存在")
    return item


def allocations_for(db: Session, items: list[BudgetItem]) -> dict[str, list[Allocation]]:
    allocations = defaultdict(list)
    if items:
        rows = db.scalars(select(MonthlyAllocation).where(
            MonthlyAllocation.item_id.in_([item.id for item in items]),
        ).order_by(MonthlyAllocation.month))
        for row in rows:
            allocations[row.item_id].append(Allocation(month=row.month, amount=row.amount))
    return allocations


def effective(item: BudgetItem, items: list[BudgetItem]) -> Decimal | None:
    if item.amount is not None:
        return item.amount
    children = [child for child in items if child.parent_id == item.id]
    if not children or any(child.amount is None for child in children):
        return None
    return sum((child.amount for child in children), Decimal(0))


def tag_group_order(budget: AnnualBudget, tags: list[BudgetTag]) -> list[str]:
    order = list(dict.fromkeys([*json.loads(budget.group_order or "[]"),
                               *(tag.group_key for tag in tags if tag.group_key)]))
    return order or (["group-1"] if tags else [])


def first_tag_group(db: Session, budget: AnnualBudget) -> str:
    tags = list(db.scalars(select(BudgetTag).where(BudgetTag.budget_id == budget.id).order_by(BudgetTag.name)))
    order = tag_group_order(budget, tags)
    occupied = {tag.group_key for tag in tags if tag.group_key}
    return next((key for key in order if key in occupied), order[0] if order else "group-1")


def shared_tag_color(db: Session, budget: AnnualBudget, name: str, fallback: str) -> str:
    color = db.scalar(select(BudgetTag.color).join(AnnualBudget, AnnualBudget.id == BudgetTag.budget_id).where(
        AnnualBudget.organization_id == budget.organization_id, BudgetTag.name == name,
    ).order_by(AnnualBudget.year.desc(), BudgetTag.id).limit(1))
    return color if color is not None else fallback


def inherit_budget_tags(db: Session, target: AnnualBudget) -> None:
    source = db.scalar(select(AnnualBudget).where(AnnualBudget.organization_id == target.organization_id,
        AnnualBudget.id != target.id).order_by(AnnualBudget.year.desc()).limit(1))
    if source is None:
        return
    target.group_order = source.group_order
    for tag in db.scalars(select(BudgetTag).where(BudgetTag.budget_id == source.id)):
        db.add(BudgetTag(budget_id=target.id, name=tag.name, color=tag.color, group_key=tag.group_key))


def synchronize_budget_tags(db: Session, source: AnnualBudget, actor_id: str,
                            renamed: dict[str, str] | None = None) -> None:
    source_tags = {tag.name: tag for tag in db.scalars(select(BudgetTag).where(BudgetTag.budget_id == source.id))}
    budgets = list(db.scalars(select(AnnualBudget).where(AnnualBudget.organization_id == source.organization_id,
        AnnualBudget.id != source.id).order_by(AnnualBudget.id).with_for_update()
        .execution_options(populate_existing=True)))
    for budget in budgets:
        before = snapshot(db, budget).model_dump_json()
        tags = {tag.name: tag for tag in db.scalars(select(BudgetTag).where(BudgetTag.budget_id == budget.id))}
        dirty = False
        for old, new in (renamed or {}).items():
            if old == new or old not in tags:
                continue
            if new in tags:
                raise HTTPException(422, "其他年度存在同名标签，请先处理名称冲突")
            tag = tags.pop(old)
            tag.name = new
            tags[new] = tag
            dirty = True
        for name, origin in source_tags.items():
            tag = tags.get(name)
            if tag is None:
                db.add(BudgetTag(budget_id=budget.id, name=name, color=origin.color, group_key=origin.group_key))
                dirty = True
            elif (tag.color, tag.group_key) != (origin.color, origin.group_key):
                tag.color, tag.group_key = origin.color, origin.group_key
                dirty = True
        for name, tag in tags.items():
            if name not in source_tags:
                db.execute(delete(BudgetItemTag).where(BudgetItemTag.tag_id == tag.id))
                db.delete(tag)
                dirty = True
        if budget.group_order != source.group_order:
            budget.group_order = source.group_order
            dirty = True
        if not dirty:
            continue
        changed = db.execute(update(AnnualBudget).where(AnnualBudget.id == budget.id,
            AnnualBudget.version == budget.version).values(version=AnnualBudget.version + 1)
            .execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "关联年度预算已变化，请刷新后重试")
        db.flush()
        db.refresh(budget)
        record(db, source.organization_id, actor_id, budget.id, "budget.tags.sync",
               before, snapshot(db, budget).model_dump_json())


def migrate_shared_budget_tags(db: Session) -> None:
    organization_ids = list(db.scalars(select(AnnualBudget.organization_id).distinct()))
    for organization_id in organization_ids:
        db.scalar(select(Organization.id).where(Organization.id == organization_id).with_for_update())
        budgets = list(db.scalars(select(AnnualBudget).where(AnnualBudget.organization_id == organization_id)
            .order_by(AnnualBudget.year.desc()).with_for_update().execution_options(populate_existing=True)))
        budget_tags = {budget.id: list(db.scalars(select(BudgetTag).where(BudgetTag.budget_id == budget.id)
            .order_by(BudgetTag.name))) for budget in budgets}
        source = next((budget for budget in budgets if budget_tags[budget.id]), None)
        if source is None:
            continue
        before = snapshot(db, source).model_dump_json()
        source_tags = {tag.name: tag for tag in budget_tags[source.id]}
        first_group = first_tag_group(db, source)
        order = json.dumps(tag_group_order(source, budget_tags[source.id]))
        catalog = {}
        for budget in budgets:
            for tag in budget_tags[budget.id]:
                catalog.setdefault(tag.name, (tag.color,
                    tag.group_key or first_group if budget.id == source.id else first_group))
        dirty = source.group_order != order
        source.group_order = order
        for name, (color, group) in catalog.items():
            tag = source_tags.get(name)
            if tag is None:
                db.add(BudgetTag(budget_id=source.id, name=name, color=color, group_key=group))
                dirty = True
            elif (tag.color, tag.group_key) != (color, group):
                tag.color, tag.group_key = color, group
                dirty = True
        if dirty:
            source.version += 1
            db.flush()
            record(db, organization_id, source.created_by, source.id, "budget.tags.share.migrate",
                   before, snapshot(db, source).model_dump_json())
        synchronize_budget_tags(db, source, source.created_by)
        db.commit()


def snapshot(db: Session, budget: AnnualBudget) -> BudgetRead:
    items = items_for(db, budget.id)
    allocations = allocations_for(db, items)
    tags = list(db.scalars(select(BudgetTag).where(BudgetTag.budget_id == budget.id).order_by(BudgetTag.name)))
    by_tag = {tag.id: TagRead(id=tag.id, name=tag.name, color=tag.color, group_key=tag.group_key) for tag in tags}
    item_tags = defaultdict(list)
    for link in db.scalars(select(BudgetItemTag).where(BudgetItemTag.tag_id.in_(by_tag))):
        item_tags[link.item_id].append(by_tag[link.tag_id])
    for values in item_tags.values():
        values.sort(key=lambda tag: (tag.name, tag.id))
    roots = [item for item in items if item.parent_id is None]
    totals = [effective(item, items) for item in roots]
    total = None if any(value is None for value in totals) else sum(totals, Decimal(0))
    return BudgetRead(
        id=budget.id, year=budget.year, name=budget.name, currency=budget.currency,
        description=budget.description, status=budget.status, version=budget.version,
        locked_at=(budget.locked_at.replace(tzinfo=UTC) if budget.locked_at is not None
                   and budget.locked_at.tzinfo is None else budget.locked_at), total=total,
        tags=list(by_tag.values()), group_order=tag_group_order(budget, tags), items=[ItemRead(
            id=item.id, parent_id=item.parent_id, name=item.name, amount=item.amount,
            color=item_tags[item.id][0].color if item_tags[item.id] else "#899187", icon=item.icon, description=item.description,
            active=item.active, sort_order=item.sort_order,
            effective_amount=effective(item, items), allocations=allocations[item.id], tags=item_tags[item.id],
        ) for item in items],
    )


def quantum(currency: str) -> Decimal:
    return Decimal(1) if currency == "JPY" else Decimal("0.01")


def validate_money(value: Decimal | None, currency: str) -> None:
    if value is not None and value != value.quantize(quantum(currency)):
        raise HTTPException(422, "预算金额必须符合币种最小货币单位")


def set_allocations(db: Session, item: BudgetItem, values: list[Allocation]) -> None:
    months = [value.month for value in values]
    if len(months) != len(set(months)):
        raise HTTPException(422, "月份不能重复")
    db.execute(delete(MonthlyAllocation).where(MonthlyAllocation.item_id == item.id))
    db.add_all([MonthlyAllocation(item_id=item.id, month=value.month, amount=value.amount)
                for value in values])


def set_tags(db: Session, item: BudgetItem, tag_ids: list[str]) -> None:
    if len(set(tag_ids)) != len(tag_ids):
        raise HTTPException(422, "标签不能重复")
    valid = set(db.scalars(select(BudgetTag.id).where(BudgetTag.budget_id == item.budget_id)))
    if not set(tag_ids) <= valid:
        raise HTTPException(422, "标签不属于当前预算")
    db.execute(delete(BudgetItemTag).where(BudgetItemTag.item_id == item.id))
    db.add_all([BudgetItemTag(item_id=item.id, tag_id=tag_id) for tag_id in tag_ids])


def validate(db: Session, budget: AnnualBudget, locking: bool = False) -> None:
    db.flush()
    items = items_for(db, budget.id)
    allocations = allocations_for(db, items)
    names = set()
    if locking and not items:
        raise HTTPException(422, "空预算不能定档，请先添加预算项目")
    for item in items:
        key = (item.parent_id, item.name)
        if key in names:
            raise HTTPException(422, "同层预算项目名称不能重复")
        names.add(key)
        if item.parent_id:
            raise HTTPException(422, "预算项目仅支持单层结构，请使用标签分类")
        validate_money(item.amount, budget.currency)
        children = [child for child in items if child.parent_id == item.id]
        if children and allocations[item.id]:
            raise HTTPException(422, "复合父项目不能安排月份，请先指定承接子项目")
        if children and item.amount is not None:
            child_total = sum((child.amount or Decimal(0) for child in children), Decimal(0))
            if child_total > item.amount:
                raise HTTPException(422, "子项目预算合计不能超过父项目总额")
        for allocation in allocations[item.id]:
            validate_money(allocation.amount, budget.currency)
        allocated = sum((value.amount for value in allocations[item.id]), Decimal(0))
        if allocations[item.id] and (item.amount is None or allocated > item.amount):
            raise HTTPException(422, "须先确定项目金额，且月份安排合计不能超过项目总额")
        value = effective(item, items)
        if value is not None and value > Decimal("999999999999999.9999"):
            raise HTTPException(422, "项目汇总金额过大")
        if locking and item.active and value is None:
            raise HTTPException(422, f"项目“{item.name}”金额须填写完整（允许为 0）才能定档")


@contextmanager
def edit(db: Session, actor: Membership, budget_id: str, version: int,
         action: str, correction: bool = False, reason: str = "", copying: bool = False,
         tag_metadata: bool = False):
    """Serialize every tree mutation on one budget-wide optimistic version."""
    try:
        if tag_metadata or copying:
            db.scalar(select(Organization.id).where(Organization.id == actor.organization_id).with_for_update())
        budget = find_budget(db, actor.organization_id, budget_id)
        expected_status = budget.status if copying or tag_metadata else ("locked" if correction else "draft")
        if budget.status != expected_status:
            raise HTTPException(409, "定档预算只能通过管理员例外更正入口修改"
                                if not correction else "例外更正仅适用于已定档预算")
        changed = db.execute(update(AnnualBudget).where(
            AnnualBudget.id == budget.id,
            AnnualBudget.organization_id == actor.organization_id,
            AnnualBudget.version == version, AnnualBudget.status == expected_status,
        ).values(version=AnnualBudget.version + (0 if copying else 1))
            .execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "预算已被修改，请刷新后重试")
        # Read the tree after obtaining the write guard, never before it.
        before = snapshot(db, budget).model_dump_json()
        db.refresh(budget)
        yield budget
        validate(db, budget, locking=budget.status == "locked")
        after = snapshot(db, budget).model_dump_json()
        if correction:
            after = json.dumps({"reason": reason, "budget": json.loads(after)}, ensure_ascii=False)
        record(db, actor.organization_id, actor.user_id, budget.id, action, before, after)
        db.commit()
    except Exception:
        db.rollback()
        raise
