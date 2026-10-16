from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis.schemas import DetailPage, Overview
from app.analysis.service import calculate
from app.budget.models import AnnualBudget, BudgetItem, BudgetTag, BudgetItemTag
from app.budget.service import snapshot
from app.consumption.models import Consumption
from app.consumption.schemas import ConsumptionRead
from app.core.database import get_db
from app.distribution.models import Distribution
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
    return calculate(year, month, currency, snapshot(db, budget) if budget else None, rows)


@router.get("/consumptions", response_model=DetailPage)
def details(year: int = Query(ge=2000, le=2200),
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
    count = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(Consumption.accounting_on.desc(), Consumption.id)
                      .offset(offset).limit(limit)).all()
    return DetailPage(items=[ConsumptionRead.model_validate(item) for item, _ in rows], total=count)
