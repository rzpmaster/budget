from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis.schemas import DetailPage, DetailConsumption, Overview
from app.analysis.service import calculate, attach_expense_tag_spending
from app.budget.models import AnnualBudget, BudgetItem, BudgetTag, BudgetItemTag
from app.budget.service import snapshot
from app.consumption.refunds import RefundLink, annotate
from app.consumption.models import Consumption
from app.consumption.schemas import ConsumptionRead
from app.core.database import get_db
from app.distribution.models import Distribution
from app.distribution.classification import Classifier
from app.distribution.service import view
from app.identity.access import current_member
from app.identity.models import Membership, Organization

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/analysis", tags=["analysis"])


def scoped_query(organization_id: str, year: int, currency: str):
    return select(Consumption, Distribution).outerjoin(
        Distribution, Distribution.consumption_id == Consumption.id,
    ).where(Consumption.organization_id == organization_id,
            Consumption.accounting_on >= date(year, 1, 1),
            Consumption.accounting_on < date(year + 1, 1, 1),
            Consumption.currency == currency, Consumption.deleted_at.is_(None))


@router.get("/overview", response_model=Overview)
def overview(year: int = Query(ge=2000, le=2200),
              month: int | None = Query(default=None, ge=1, le=12),
              currency: str | None = Query(default=None, pattern=r"^[A-Z]{3}$"),
              actor: Membership = Depends(current_member), db: Session = Depends(get_db)):
    organization = db.get(Organization, actor.organization_id)
    currency = currency or organization.currency
    month = month or datetime.now(ZoneInfo(organization.timezone)).month
    budget = db.scalar(select(AnnualBudget).where(
        AnnualBudget.organization_id == actor.organization_id,
        AnnualBudget.year == year, AnnualBudget.currency == currency,
    ))
    rows = db.execute(scoped_query(actor.organization_id, year, currency)).all()
    result = calculate(year, month, currency, snapshot(db, budget) if budget else None, rows)
    labeled = Classifier(db, actor.organization_id).enrich([view(item, link) for item, link in rows])
    labels = {row.consumption.id: row.tags for row in labeled}
    refund_origins = dict(db.execute(select(RefundLink.refund_id, RefundLink.original_id).where(
        RefundLink.organization_id == actor.organization_id,
        RefundLink.refund_id.in_([item.id for item, _ in rows]),
    )).all())
    return attach_expense_tag_spending(result, rows, labels, refund_origins)


@router.get("/consumptions", response_model=DetailPage)
def details(year: int = Query(ge=2000, le=2200),
             group_refunds: bool = False,
             sort_by: Literal["date", "expense_tag"] = "date",
             expense_tag_id: str | None = None,
             month: int | None = Query(default=None, ge=1, le=12),
             currency: str | None = Query(default=None, pattern=r"^[A-Z]{3}$"),
             item_id: str | None = None,
             tag_id: str | None = None,
             state: Literal["project", "outside", "unclassified"] | None = None,
             offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
             actor: Membership = Depends(current_member), db: Session = Depends(get_db)):
    organization = db.get(Organization, actor.organization_id)
    currency = currency or organization.currency
    query = scoped_query(actor.organization_id, year, currency).where(Consumption.status == "confirmed")
    if month:
        end = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
        query = query.where(Consumption.accounting_on >= date(year, month, 1), Consumption.accounting_on < end)
    if tag_id and item_id:
        raise HTTPException(422, "条目与标签不能同时筛选")
    if tag_id:
        if state in {"outside", "unclassified"}:
            raise HTTPException(422, "标签明细不能同时选择预算外或未归类状态")
        budget = db.scalar(select(AnnualBudget).where(
            AnnualBudget.organization_id == actor.organization_id, AnnualBudget.year == year, AnnualBudget.currency == currency,
        ))
        tag = db.get(BudgetTag, tag_id) if tag_id != "__untagged__" else None
        if not budget or (tag_id != "__untagged__" and (not tag or tag.budget_id != budget.id)):
            raise HTTPException(404, "预算标签不存在")
        items = select(BudgetItem.id).where(BudgetItem.budget_id == budget.id, BudgetItem.deleted_at.is_(None))
        if tag_id == "__untagged__":
            items = items.where(~select(BudgetItemTag.item_id).where(BudgetItemTag.item_id == BudgetItem.id).exists())
        else:
            items = items.where(BudgetItem.id.in_(select(BudgetItemTag.item_id).where(BudgetItemTag.tag_id == tag_id)))
        query = query.where(Distribution.state == "project", Distribution.item_id.in_(items))
    elif item_id:
        if state in {"outside", "unclassified"}:
            raise HTTPException(422, "项目明细不能同时选择预算外或未归类状态")
        item = db.scalar(select(BudgetItem).join(AnnualBudget).where(
            BudgetItem.id == item_id, BudgetItem.deleted_at.is_(None),
            AnnualBudget.organization_id == actor.organization_id,
            AnnualBudget.year == year, AnnualBudget.currency == currency,
        ))
        if item is None:
            raise HTTPException(404, "预算项目不存在")
        ids = list(db.scalars(select(BudgetItem.id).where(
            BudgetItem.parent_id == item.id, BudgetItem.deleted_at.is_(None),
        ))) or [item.id]
        query = query.where(Distribution.state == "project", Distribution.item_id.in_(ids))
    elif state == "unclassified":
        query = query.where(Distribution.consumption_id.is_(None))
    elif state:
        query = query.where(Distribution.state == state)
    if group_refunds:
        query = query.where(Consumption.id.not_in(select(RefundLink.refund_id).where(RefundLink.organization_id == actor.organization_id)))
    if expense_tag_id:
        classifier = Classifier(db, actor.organization_id)
        if expense_tag_id != "__untagged__" and expense_tag_id not in classifier.tags:
            raise HTTPException(404, "消费标签不存在")
        candidates = db.execute(query).all()
        labeled = classifier.enrich([view(item, link) for item, link in candidates])
        matching_ids = [row.consumption.id for row in labeled if
                        (not row.tags if expense_tag_id == "__untagged__" else
                         any(tag.id == expense_tag_id for tag in row.tags))]
        query = query.where(Consumption.id.in_(matching_ids))
    count = db.scalar(select(func.count()).select_from(query.subquery()))
    if sort_by == "expense_tag":
        candidates = db.execute(query.order_by(Consumption.accounting_on.desc(), Consumption.id)).all()
        labeled = Classifier(db, actor.organization_id).enrich([view(item, link) for item, link in candidates])
        names = {row.consumption.id: tuple(tag.name for tag in row.tags) for row in labeled}
        candidates.sort(key=lambda row: (not names[row[0].id], names[row[0].id]))
        rows = candidates[offset:offset + limit]
    else:
        rows = db.execute(query.order_by(Consumption.accounting_on.desc(), Consumption.id)
                          .offset(offset).limit(limit)).all()
    facts = [item for item, _ in rows]
    grouped = {}
    if group_refunds:
        annotate(db, facts)
        refunds = db.execute(select(RefundLink.original_id, Consumption).join(
            Consumption, Consumption.id == RefundLink.refund_id,
        ).where(RefundLink.organization_id == actor.organization_id,
                RefundLink.original_id.in_([item.id for item in facts]),
                Consumption.organization_id == actor.organization_id,
                Consumption.status == "confirmed", Consumption.deleted_at.is_(None))
            .order_by(Consumption.occurred_on, Consumption.id)).all()
        for original_id, refund in refunds:
            grouped.setdefault(original_id, []).append(ConsumptionRead.model_validate(refund))
    labels_by_id = {row.consumption.id: row.tags for row in Classifier(db, actor.organization_id).enrich([view(item, link) for item, link in rows])}
    return DetailPage(items=[DetailConsumption(**ConsumptionRead.model_validate(item).model_dump(), refunds=grouped.get(item.id, []), tags=labels_by_id.get(item.id, [])) for item in facts], total=count)
