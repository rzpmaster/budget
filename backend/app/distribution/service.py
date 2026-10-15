import json

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.budget.models import AnnualBudget, BudgetItem
from app.consumption.models import Consumption
from app.consumption.schemas import ConsumptionRead
from app.core.audit import record
from app.core.database import utc_now
from app.distribution.models import Distribution
from app.distribution.schemas import Assignment, DistributionRead
from app.identity.access import can_edit_consumption
from app.identity.models import Membership


def view(item: Consumption, link: Distribution | None) -> DistributionRead:
    return DistributionRead(
        consumption=ConsumptionRead.model_validate(item),
        state=link.state if link else "unclassified",
        budget_id=link.budget_id if link else None,
        item_id=link.item_id if link else None,
        method=link.method if link else None,
        reason=link.reason if link else "",
    )


def locked_budget(db: Session, organization_id: str, budget_id: str,
                  expected_version: int | None = None) -> AnnualBudget:
    conditions = [AnnualBudget.id == budget_id,
                  AnnualBudget.organization_id == organization_id]
    if expected_version is not None:
        conditions.append(AnnualBudget.version == expected_version)
    # A no-op conditional update serializes against budget corrections without
    # changing its content or public version. All distribution writers lock
    # consumption rows first, then budget rows, each in sorted ID order.
    changed = db.execute(update(AnnualBudget).where(*conditions).values(
        version=AnnualBudget.version,
    ).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        exists = db.scalar(select(AnnualBudget.id).where(
            AnnualBudget.id == budget_id, AnnualBudget.organization_id == organization_id,
        ))
        raise HTTPException(409 if exists else 404, "预算不存在或版本已变化，请刷新")
    budget = db.scalar(select(AnnualBudget).where(
        AnnualBudget.id == budget_id, AnnualBudget.organization_id == organization_id,
    ).execution_options(populate_existing=True))
    if budget.status != "locked":
        raise HTTPException(409, "预算定档后才能开始消费分发")
    return budget


def validate_target(db: Session, item: Consumption, assignment: Assignment,
                    budget: AnnualBudget) -> None:
    if budget.year != item.accounting_on.year:
        raise HTTPException(422, "消费核算年度与目标预算不一致")
    if assignment.state == "outside":
        return
    if item.currency != budget.currency:
        raise HTTPException(422, "消费币种与预算不一致")
    target = db.scalar(select(BudgetItem).where(
        BudgetItem.id == assignment.item_id, BudgetItem.budget_id == budget.id,
        BudgetItem.deleted_at.is_(None),
    ).execution_options(populate_existing=True))
    if not target:
        raise HTTPException(404, "预算项目不存在")
    parent = db.get(BudgetItem, target.parent_id) if target.parent_id else None
    if not target.active or (parent and (not parent.active or parent.deleted_at is not None)):
        raise HTTPException(422, "停用项目不能接收新的消费分发")
    children = db.scalar(select(BudgetItem.id).where(
        BudgetItem.parent_id == target.id, BudgetItem.deleted_at.is_(None),
    ))
    if children:
        raise HTTPException(422, "消费只能归入叶子预算项目")


def assign(db: Session, actor: Membership, assignments: list[Assignment]) -> list[DistributionRead]:
    try:
        ids = [value.consumption_id for value in assignments]
        if len(set(ids)) != len(ids):
            raise HTTPException(422, "同一笔消费不能在批量请求中重复出现")
        by_id = {value.consumption_id: value for value in assignments}
        items = {}
        before = {}
        for item_id in sorted(ids):
            from app.consumption.refunds import RefundLink
            if db.get(RefundLink, item_id):
                raise HTTPException(422, "refund_distribution_follows_original")
            request = by_id[item_id]
            item = db.scalar(select(Consumption).where(
                Consumption.id == item_id, Consumption.organization_id == actor.organization_id,
                Consumption.deleted_at.is_(None),
            ).execution_options(populate_existing=True))
            if not item:
                raise HTTPException(404, "消费不存在")
            if not can_edit_consumption(actor, item.created_by):
                raise HTTPException(403, "当前仅有只读权限")
            changed = db.execute(update(Consumption).where(
                Consumption.id == item_id, Consumption.organization_id == actor.organization_id,
                Consumption.version == request.version, Consumption.deleted_at.is_(None),
            ).values(version=Consumption.version + 1).execution_options(synchronize_session=False))
            if changed.rowcount != 1:
                raise HTTPException(409, "消费已被修改，请刷新后重试")
            before[item_id] = view(item, db.get(Distribution, item_id)).model_dump_json()
            db.refresh(item)
            if request.state != "unclassified" and item.status != "confirmed":
                raise HTTPException(422, "仅已确认消费可以分发到预算")
            items[item_id] = item

        versions = {}
        for request in assignments:
            if request.budget_id is not None:
                if (request.budget_id in versions
                        and versions[request.budget_id] != request.budget_version):
                    raise HTTPException(422, "同一预算不能指定多个版本")
                versions[request.budget_id] = request.budget_version
        budgets = {budget_id: locked_budget(db, actor.organization_id, budget_id, versions[budget_id])
                   for budget_id in sorted(versions)}

        for request in assignments:
            item = items[request.consumption_id]
            link = db.get(Distribution, item.id)
            if request.state == "unclassified":
                if link:
                    db.delete(link)
                result_link = None
            else:
                validate_target(db, item, request, budgets[request.budget_id])
                if link is None:
                    link = Distribution(consumption_id=item.id, organization_id=actor.organization_id)
                    db.add(link)
                link.state, link.budget_id, link.item_id = (
                    request.state, request.budget_id, request.item_id,
                )
                link.assigned_by, link.method, link.reason = actor.user_id, "manual", request.reason
                link.updated_at = utc_now()
                result_link = link
            record(db, actor.organization_id, actor.user_id, item.id, "distribution.assign",
                   before=before[item.id], after=view(item, result_link).model_dump_json())
            db.flush()
            refund_ids = list(db.scalars(select(RefundLink.refund_id).where(RefundLink.original_id == item.id)))
            inherit_refund_distribution(db, actor, item.id, refund_ids)
        db.flush()
        results = [view(items[value.consumption_id], db.get(Distribution, value.consumption_id))
                   for value in assignments]
        db.commit()
        return results
    except Exception:
        db.rollback()
        raise


def reconcile_consumption(db: Session, actor: Membership, item: Consumption) -> None:
    """Called inside a consumption write transaction; deletion keeps links for restoration."""
    link = db.get(Distribution, item.id)
    if link is None or item.deleted_at is not None:
        return
    budget = locked_budget(db, actor.organization_id, link.budget_id)
    invalid = (budget.year != item.accounting_on.year or item.status != "confirmed"
               or (link.state == "project" and budget.currency != item.currency))
    if invalid:
        before = view(item, link).model_dump_json()
        db.delete(link)
        record(db, actor.organization_id, actor.user_id, item.id, "distribution.invalidate",
               before=before, after=json.dumps({"state": "unclassified",
                   "reason": "消费核算年度、币种或确认状态变化，原归属不再有效"}, ensure_ascii=False))


def inherit_refund_distribution(db, actor, original_id, refund_ids):
    """A linked refund always offsets the same budget item as its original expense."""
    original = db.get(Distribution, original_id)
    for refund_id in refund_ids:
        link = db.get(Distribution, refund_id)
        if original is None:
            if link:
                db.delete(link)
        else:
            if link is None:
                link = Distribution(consumption_id=refund_id, organization_id=actor.organization_id)
                db.add(link)
            link.budget_id, link.item_id, link.state = original.budget_id, original.item_id, original.state
            link.assigned_by, link.method, link.reason = actor.user_id, "refund", "refund_follows_original"
            link.updated_at = utc_now()
        record(db, actor.organization_id, actor.user_id, refund_id, "distribution.refund.inherit")
