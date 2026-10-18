from typing import Literal
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.consumption.models import Consumption
from app.consumption.refunds import RefundLink, annotate
from app.core.database import get_db
from app.distribution.models import Distribution
from app.distribution.schemas import Assignment, AssignmentBatch, DistributionPage, DistributionRead
from app.distribution.service import assign, view
from app.distribution.classification import Classifier, router as classification_router
from app.identity.access import current_member, can_edit_consumption
from app.identity.models import Membership

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/distribution",
                   tags=["distribution"])


@router.get("", response_model=DistributionPage)
def list_distribution(year: int | None = Query(default=None, ge=2000, le=2200),
                       state: Literal["project", "outside", "unclassified"] | None = None,
                       currency: str | None = Query(default=None, pattern=r"^[A-Z]{3}$"),
                       tag_id: str | None = None,
                       offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                       actor: Membership = Depends(current_member), db: Session = Depends(get_db)):
    conditions = [Consumption.organization_id == actor.organization_id,
                  Consumption.deleted_at.is_(None), Consumption.status == "confirmed",
                  Consumption.id.not_in(select(RefundLink.refund_id))]
    if year is not None:
        conditions.extend([Consumption.accounting_on >= date(year, 1, 1),
                           Consumption.accounting_on < date(year + 1, 1, 1)])
    if currency is not None:
        conditions.append(Consumption.currency == currency)
    if state == "unclassified":
        conditions.append(Distribution.consumption_id.is_(None))
    elif state is not None:
        conditions.append(Distribution.state == state)
    query = select(Consumption, Distribution).outerjoin(
        Distribution, Distribution.consumption_id == Consumption.id,
    ).where(*conditions)
    classifier = Classifier(db, actor.organization_id)
    if tag_id and tag_id != "__untagged__" and tag_id not in classifier.tags:
        raise HTTPException(404, "消费标签不存在")
    if tag_id:
        rows = db.execute(query.order_by(Consumption.accounting_on.desc(), Consumption.id)).all()
        results = classifier.enrich([view(item, link) for item, link in rows])
        results = [row for row in results if (not row.tags if tag_id == "__untagged__" else any(tag.id == tag_id for tag in row.tags))]
        page = results[offset:offset + limit]
        facts = {item.id: item for item, _ in rows}
        annotate(db, [facts[row.consumption.id] for row in page])
        for row in page:
            from app.consumption.schemas import ConsumptionRead
            row.consumption = ConsumptionRead.model_validate(facts[row.consumption.id])
        return DistributionPage(items=page, total=len(results))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(Consumption.accounting_on.desc(), Consumption.id)
                      .offset(offset).limit(limit)).all()
    annotate(db, [item for item, _ in rows])
    return DistributionPage(items=classifier.enrich([view(item, link) for item, link in rows]), total=total)


@router.get("/record/{consumption_id}", response_model=DistributionRead)
def distribution_record(consumption_id: str, actor: Membership = Depends(current_member),
                        db: Session = Depends(get_db)):
    item = db.scalar(select(Consumption).where(Consumption.id == consumption_id,
        Consumption.organization_id == actor.organization_id, Consumption.deleted_at.is_(None)))
    if item is None:
        raise HTTPException(404, "消费不存在")
    return Classifier(db, actor.organization_id).enrich([view(item, db.get(Distribution, item.id))])[0]


@router.put("", response_model=DistributionRead)
def assign_one(payload: Assignment, actor: Membership = Depends(current_member),
                db: Session = Depends(get_db)):
    return Classifier(db, actor.organization_id).enrich(assign(db, actor, [payload]))[0]


@router.post("/batch", response_model=list[DistributionRead])
def assign_batch(payload: AssignmentBatch, actor: Membership = Depends(current_member),
                  db: Session = Depends(get_db)):
    return Classifier(db, actor.organization_id).enrich(assign(db, actor, payload.assignments))


@router.post("/auto")
def auto_assign(year: int = Query(ge=2000, le=2200),
                actor: Membership = Depends(current_member), db: Session = Depends(get_db)):
    facts = list(db.scalars(select(Consumption).outerjoin(
        Distribution, Distribution.consumption_id == Consumption.id,
    ).where(Consumption.organization_id == actor.organization_id,
            Consumption.deleted_at.is_(None), Consumption.status == "confirmed",
            Consumption.accounting_on >= date(year, 1, 1),
            Consumption.accounting_on < date(year + 1, 1, 1),
            Distribution.consumption_id.is_(None),
            Consumption.id.not_in(select(RefundLink.refund_id)))))
    classifier = Classifier(db, actor.organization_id)
    rows = classifier.enrich([view(item, None) for item in facts])
    targets = {item.id: item for item in classifier.targets}
    assignments = []
    counts = {"assigned": 0, "ambiguous": 0, "unmatched": 0, "read_only": 0}
    for row in rows:
        if not can_edit_consumption(actor, row.consumption.created_by):
            counts["read_only"] += 1
        elif len(row.candidates) > 1:
            counts["ambiguous"] += 1
        elif not row.candidates:
            counts["unmatched"] += 1
        else:
            target = targets[row.candidates[0].item_id]
            budget = classifier.budgets[target.budget_id]
            assignments.append(Assignment(
                consumption_id=row.consumption.id, version=row.consumption.version,
                state="project", budget_id=budget.id, budget_version=budget.version,
                item_id=target.id, reason="auto_unique_tag_match",
            ))
    if assignments:
        counts["assigned"] = len(assign(db, actor, assignments))
    return counts


router.include_router(classification_router)
