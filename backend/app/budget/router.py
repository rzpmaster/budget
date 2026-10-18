from decimal import Decimal
import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.budget.models import AnnualBudget, BudgetItem, BudgetTag, BudgetItemTag
from app.budget.flatten import FlatBudgetMigration
from app.budget.schemas import (
    Allocation, AllocationPreset, AllocationsUpdate, BudgetCreate, BudgetRead, BudgetUpdate,
    CopyBudget, Correction, ItemCreate, ItemUpdate, Version, TagWrite,
    TagColorsWrite, TagGroupOrderWrite, TagGroupWrite,
)
from app.budget.service import (
    allocations_for, edit, find_budget, find_item, items_for, quantum,
    set_allocations, set_tags, snapshot, validate, validate_money, first_tag_group, tag_group_order,
    shared_tag_color, synchronize_budget_tags, inherit_budget_tags,
)
from app.core.audit import record
from app.core.database import get_db, utc_now
from app.identity.access import administrator, current_member
from app.identity.models import Membership, Organization

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/budgets", tags=["budget"])
MAX_BUDGET_TAG_GROUPS = 7


@router.get("", response_model=list[BudgetRead])
def list_budgets(actor: Membership = Depends(current_member), db: Session = Depends(get_db)):
    budgets = db.scalars(select(AnnualBudget).where(
        AnnualBudget.organization_id == actor.organization_id,
    ).order_by(AnnualBudget.year.desc())).all()
    return [snapshot(db, budget) for budget in budgets]


def insert_budget(db: Session, actor: Membership, payload: BudgetCreate, inherit_tags: bool = True) -> AnnualBudget:
    db.scalar(select(Organization.id).where(Organization.id == actor.organization_id).with_for_update())
    budget = AnnualBudget(organization_id=actor.organization_id, created_by=actor.user_id,
                          **payload.model_dump())
    db.add(budget)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "该组织该年度已有预算") from None
    db.add(FlatBudgetMigration(budget_id=budget.id))
    if inherit_tags:
        inherit_budget_tags(db, budget)
    return budget


@router.post("", response_model=BudgetRead, status_code=201)
def create_budget(payload: BudgetCreate, actor: Membership = Depends(administrator),
                  db: Session = Depends(get_db)):
    budget = insert_budget(db, actor, payload)
    record(db, actor.organization_id, actor.user_id, budget.id, "budget.create",
           after=snapshot(db, budget).model_dump_json())
    db.commit()
    return snapshot(db, budget)


@router.get("/{budget_id}", response_model=BudgetRead)
def get_budget(budget_id: str, actor: Membership = Depends(current_member),
               db: Session = Depends(get_db)):
    return snapshot(db, find_budget(db, actor.organization_id, budget_id))


@router.put("/{budget_id}", response_model=BudgetRead)
def update_budget(budget_id: str, payload: BudgetUpdate,
                  actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.update") as budget:
        if payload.year != budget.year or payload.currency != budget.currency:
            raise HTTPException(422, "预算年份及币种不可修改，请新建对应年度预算")
        budget.name, budget.description = payload.name, payload.description
    return snapshot(db, budget)


def add_item(db: Session, budget: AnnualBudget, payload: ItemCreate,
             parent_id: str | None = None) -> BudgetItem:
    siblings = [item for item in items_for(db, budget.id) if item.parent_id == parent_id]
    item = BudgetItem(budget_id=budget.id, parent_id=parent_id,
                      sort_order=max((row.sort_order for row in siblings), default=-1) + 1,
                      **payload.model_dump(exclude={"version", "allocations", "tag_ids"}))
    db.add(item)
    db.flush()
    set_allocations(db, item, payload.allocations)
    set_tags(db, item, payload.tag_ids)
    return item


@router.post("/{budget_id}/items", response_model=BudgetRead, status_code=201)
def create_item(budget_id: str, payload: ItemCreate,
                actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.item.create") as budget:
        add_item(db, budget, payload)
    return snapshot(db, budget)


@router.post("/{budget_id}/items/{parent_id}/children", response_model=BudgetRead, status_code=201)
def create_child(budget_id: str, parent_id: str, payload: ItemCreate,
                 inherit_allocations: bool = False, actor: Membership = Depends(administrator),
                 db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.child.create") as budget:
        raise HTTPException(422, "预算项目仅支持单层结构，请使用标签分类")
    return snapshot(db, budget)


def replace_item(db: Session, item: BudgetItem, payload: ItemUpdate) -> None:
    for key, value in payload.model_dump(exclude={
        "version", "allocations", "reason", "confirmed", "tag_ids",
    }).items():
        setattr(item, key, value)
    if payload.allocations is not None:
        set_allocations(db, item, payload.allocations)
    if payload.tag_ids is not None:
        set_tags(db, item, payload.tag_ids)


@router.put("/{budget_id}/items/{item_id}", response_model=BudgetRead)
def update_item(budget_id: str, item_id: str, payload: ItemUpdate,
                actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.item.update") as budget:
        replace_item(db, find_item(db, budget, item_id), payload)
    return snapshot(db, budget)


@router.put("/{budget_id}/items/{item_id}/allocations", response_model=BudgetRead)
def update_allocations(budget_id: str, item_id: str, payload: AllocationsUpdate,
                       actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.allocations.update") as budget:
        set_allocations(db, find_item(db, budget, item_id), payload.allocations)
    return snapshot(db, budget)


@router.post("/{budget_id}/items/{item_id}/allocation-preset", response_model=BudgetRead)
def preset(budget_id: str, item_id: str, payload: AllocationPreset,
           actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.allocations.preset") as budget:
        item = find_item(db, budget, item_id)
        if payload.mode == "monthly":
            if payload.monthly_amount is None:
                raise HTTPException(422, "须填写每月金额")
            item.amount = payload.monthly_amount * 12
            if item.amount > Decimal("999999999999999.9999"):
                raise HTTPException(422, "换算后的年度金额过大")
            allocations = [Allocation(month=month, amount=payload.monthly_amount)
                           for month in range(1, 13)]
        else:
            if item.amount is None:
                raise HTTPException(422, "须先确定项目金额")
            if payload.mode == "all":
                if payload.month is None:
                    raise HTTPException(422, "须指定全部安排到哪个月份")
                allocations = [Allocation(month=payload.month, amount=item.amount)]
            else:
                validate_money(item.amount, budget.currency)
                unit = quantum(budget.currency)
                units = int(item.amount / unit)
                base, remainder = divmod(units, 12)
                allocations = [Allocation(month=month, amount=(base + (month <= remainder)) * unit)
                               for month in range(1, 13)]
        set_allocations(db, item, allocations)
    return snapshot(db, budget)


@router.post("/{budget_id}/lock", response_model=BudgetRead)
def lock_budget(budget_id: str, payload: Version, actor: Membership = Depends(administrator),
                 db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.lock") as budget:
        budget.status, budget.locked_at = "locked", utc_now()
    return snapshot(db, budget)


@router.post("/{budget_id}/corrections/{item_id}", response_model=BudgetRead)
def correct_item(budget_id: str, item_id: str, payload: Correction,
                 actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.correction",
              correction=True, reason=payload.reason) as budget:
        replace_item(db, find_item(db, budget, item_id), payload)
    return snapshot(db, budget)


@router.post("/{budget_id}/items/{item_id}/delete", response_model=BudgetRead)
def delete_item(budget_id: str, item_id: str, payload: Version,
                actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.item.delete") as budget:
        item = find_item(db, budget, item_id)
        targets = [row for row in items_for(db, budget.id) if row.parent_id == item.id]
        for target in [*targets, item]:
            target.deleted_at = utc_now()
    return snapshot(db, budget)


@router.post("/{budget_id}/copy", response_model=BudgetRead, status_code=201)
def copy_budget(budget_id: str, payload: CopyBudget, actor: Membership = Depends(administrator),
                 db: Session = Depends(get_db)):
    # Use the same guard as writes so a concurrent source edit cannot produce a mixed copy.
    with edit(db, actor, budget_id, payload.source_version, "budget.copy", copying=True) as source:
        if "currency" in payload.model_fields_set and source.currency != payload.currency:
            raise HTTPException(422, "复制预算不能隐式转换币种")
        values = payload.model_dump(exclude={"source_version"})
        values["currency"] = source.currency
        target = insert_budget(db, actor, BudgetCreate(**values), inherit_tags=False)
        target.group_order = source.group_order
        source_items = items_for(db, source.id)
        allocations = allocations_for(db, source_items)
        tag_mapping = {}
        for tag in db.scalars(select(BudgetTag).where(BudgetTag.budget_id == source.id)):
            created_tag = BudgetTag(budget_id=target.id, name=tag.name, color=tag.color, group_key=tag.group_key)
            db.add(created_tag)
            db.flush()
            tag_mapping[tag.id] = created_tag.id
        mapping = {}
        for item in sorted(source_items, key=lambda row: row.parent_id is not None):
            created = BudgetItem(budget_id=target.id, parent_id=mapping.get(item.parent_id),
                                 **{key: getattr(item, key) for key in (
                                     "name", "amount", "color", "icon", "description",
                                     "sort_order", "active",
                                 )})
            db.add(created)
            db.flush()
            mapping[item.id] = created.id
            from app.distribution.classification import BudgetExpenseTag
            for link in db.scalars(select(BudgetExpenseTag).where(BudgetExpenseTag.item_id == item.id)):
                db.add(BudgetExpenseTag(item_id=created.id, tag_id=link.tag_id))
            set_allocations(db, created, allocations[item.id])
            set_tags(db, created, [tag_mapping[tag_id] for tag_id in db.scalars(
                select(BudgetItemTag.tag_id).where(BudgetItemTag.item_id == item.id))])
        validate(db, target)
        record(db, actor.organization_id, actor.user_id, target.id, "budget.create_from_copy",
               after=snapshot(db, target).model_dump_json())
    return snapshot(db, target)


@router.post("/{budget_id}/tags", response_model=BudgetRead, status_code=201)
def create_tag(budget_id: str, payload: TagWrite, actor: Membership = Depends(administrator),
               db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.tag.create", tag_metadata=True) as budget:
        if db.scalar(select(BudgetTag.id).where(BudgetTag.budget_id == budget.id, BudgetTag.name == payload.name)):
            raise HTTPException(422, "标签名称不能重复")
        color = shared_tag_color(db, budget, payload.name, payload.color)
        db.add(BudgetTag(budget_id=budget.id, name=payload.name, color=color,
                 group_key=first_tag_group(db, budget)))
        synchronize_budget_tags(db, budget, actor.user_id)
    return snapshot(db, budget)


@router.put("/{budget_id}/tags/colors", response_model=BudgetRead)
def reset_tag_colors(budget_id: str, payload: TagColorsWrite,
                      actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.tag.colors.update", tag_metadata=True) as budget:
        if len({entry.id for entry in payload.items}) != len(payload.items):
            raise HTTPException(422, "标签不能重复")
        tags = {tag.id: tag for tag in db.scalars(select(BudgetTag).where(BudgetTag.budget_id == budget.id))}
        if any(entry.id not in tags for entry in payload.items):
            raise HTTPException(404, "标签不存在或不属于当前预算")
        for entry in payload.items:
            tags[entry.id].color = entry.color
        synchronize_budget_tags(db, budget, actor.user_id)
    return snapshot(db, budget)


@router.put("/{budget_id}/tag-groups/order", response_model=BudgetRead)
def reorder_tag_groups(budget_id: str, payload: TagGroupOrderWrite,
                        actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.tag.groups.reorder", tag_metadata=True) as budget:
        if len(set(payload.groups)) != len(payload.groups):
            raise HTTPException(422, "标签组不能重复")
        budget.group_order = json.dumps(payload.groups)
        synchronize_budget_tags(db, budget, actor.user_id)
    return snapshot(db, budget)


@router.put("/{budget_id}/tags/{tag_id}/group", response_model=BudgetRead)
def move_tag_group(budget_id: str, tag_id: str, payload: TagGroupWrite,
                    actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.tag.group.update", tag_metadata=True) as budget:
        tags = list(db.scalars(select(BudgetTag).where(BudgetTag.budget_id == budget.id).order_by(BudgetTag.name)))
        tag = next((tag for tag in tags if tag.id == tag_id), None)
        if tag is None:
            raise HTTPException(404, "标签不存在或不属于当前预算")
        order = tag_group_order(budget, tags)
        fallback = first_tag_group(db, budget)
        current_groups = {entry.group_key or fallback for entry in tags}
        next_groups = {payload.group_key if entry.id == tag.id else entry.group_key or fallback for entry in tags}
        if len(next_groups) > MAX_BUDGET_TAG_GROUPS and len(next_groups) > len(current_groups):
            raise HTTPException(422, f"预算标签最多 {MAX_BUDGET_TAG_GROUPS} 个分组，请先合并已有分组")
        if payload.group_key not in order:
            order.append(payload.group_key)
        budget.group_order = json.dumps(order)
        tag.group_key = payload.group_key
        synchronize_budget_tags(db, budget, actor.user_id)
    return snapshot(db, budget)


@router.put("/{budget_id}/tags/{tag_id}", response_model=BudgetRead)
def update_tag(budget_id: str, tag_id: str, payload: TagWrite, actor: Membership = Depends(administrator),
               db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.tag.update", tag_metadata=True) as budget:
        tag = db.get(BudgetTag, tag_id)
        if not tag or tag.budget_id != budget.id:
            raise HTTPException(404, "标签不存在")
        if db.scalar(select(BudgetTag.id).where(BudgetTag.budget_id == budget.id, BudgetTag.name == payload.name, BudgetTag.id != tag_id)):
            raise HTTPException(422, "标签名称不能重复")
        old_name = tag.name
        tag.name, tag.color = payload.name, payload.color
        synchronize_budget_tags(db, budget, actor.user_id, {old_name: payload.name})
    return snapshot(db, budget)


@router.post("/{budget_id}/tags/{tag_id}/delete", response_model=BudgetRead)
def delete_tag(budget_id: str, tag_id: str, payload: Version, actor: Membership = Depends(administrator),
               db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.tag.delete", tag_metadata=True) as budget:
        tag = db.get(BudgetTag, tag_id)
        if not tag or tag.budget_id != budget.id:
            raise HTTPException(404, "标签不存在")
        db.execute(delete(BudgetItemTag).where(BudgetItemTag.tag_id == tag_id))
        db.delete(tag)
        synchronize_budget_tags(db, budget, actor.user_id)
    return snapshot(db, budget)
