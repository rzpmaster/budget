from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.budget.models import AnnualBudget, BudgetItem
from app.budget.schemas import (
    Allocation, AllocationPreset, AllocationsUpdate, BudgetCreate, BudgetRead, BudgetUpdate,
    CopyBudget, Correction, ItemCreate, ItemUpdate, Reorder, Version,
)
from app.budget.service import (
    allocations_for, edit, find_budget, find_item, items_for, quantum,
    set_allocations, snapshot, validate, validate_money,
)
from app.core.audit import record
from app.core.database import get_db, utc_now
from app.identity.access import administrator, current_member
from app.identity.models import Membership

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/budgets", tags=["budget"])


@router.get("", response_model=list[BudgetRead])
def list_budgets(actor: Membership = Depends(current_member), db: Session = Depends(get_db)):
    budgets = db.scalars(select(AnnualBudget).where(
        AnnualBudget.organization_id == actor.organization_id,
    ).order_by(AnnualBudget.year.desc())).all()
    return [snapshot(db, budget) for budget in budgets]


def insert_budget(db: Session, actor: Membership, payload: BudgetCreate) -> AnnualBudget:
    budget = AnnualBudget(organization_id=actor.organization_id, created_by=actor.user_id,
                          **payload.model_dump())
    db.add(budget)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "该组织该年度已有预算") from None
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
                      **payload.model_dump(exclude={"version", "allocations"}))
    db.add(item)
    db.flush()
    set_allocations(db, item, payload.allocations)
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
        parent = find_item(db, budget, parent_id)
        if parent.parent_id:
            raise HTTPException(422, "预算项目最多两层")
        inherited = allocations_for(db, [parent])[parent.id]
        if inherited and not inherit_allocations:
            raise HTTPException(422, "父项目已有月份安排，须明确选择迁入此子项目")
        if inherited and payload.allocations:
            raise HTTPException(422, "迁移父项目月份安排时不能同时指定子项目安排")
        child = add_item(db, budget, payload, parent.id)
        if inherited:
            set_allocations(db, parent, [])
            set_allocations(db, child, inherited)
    return snapshot(db, budget)


def replace_item(db: Session, item: BudgetItem, payload: ItemUpdate) -> None:
    for key, value in payload.model_dump(exclude={
        "version", "allocations", "reason", "confirmed",
    }).items():
        setattr(item, key, value)
    if payload.allocations is not None:
        set_allocations(db, item, payload.allocations)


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


@router.put("/{budget_id}/order", response_model=BudgetRead)
def reorder(budget_id: str, payload: Reorder, actor: Membership = Depends(administrator),
             db: Session = Depends(get_db)):
    with edit(db, actor, budget_id, payload.version, "budget.items.reorder") as budget:
        items = items_for(db, budget.id)
        by_id = {item.id: item for item in items}
        parents = [group.parent_id for group in payload.groups]
        requested = [item_id for group in payload.groups for item_id in group.item_ids]
        if len(set(parents)) != len(parents) or len(set(requested)) != len(requested):
            raise HTTPException(422, "排序组及项目不能重复")
        for parent_id in parents:
            if parent_id is not None:
                parent = by_id.get(parent_id)
                if not parent or parent.parent_id:
                    raise HTTPException(422, "目标父项目不存在或不是一级项目")
        expected = {item.id for item in items if item.parent_id in parents}
        if set(requested) != expected:
            raise HTTPException(422, "排序必须完整包含受影响组的全部项目")
        # Root and child ordering cannot be mixed to create cycles or implicit promotion.
        if None in parents and len(parents) > 1:
            raise HTTPException(422, "一级项目排序与子项目移动须分开执行")
        for group in payload.groups:
            for index, item_id in enumerate(group.item_ids):
                by_id[item_id].parent_id = group.parent_id
                by_id[item_id].sort_order = index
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
        target = insert_budget(db, actor, BudgetCreate(**values))
        source_items = items_for(db, source.id)
        allocations = allocations_for(db, source_items)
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
            set_allocations(db, created, allocations[item.id])
        validate(db, target)
        record(db, actor.organization_id, actor.user_id, target.id, "budget.create_from_copy",
               after=snapshot(db, target).model_dump_json())
    return snapshot(db, target)
