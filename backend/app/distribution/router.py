from typing import Literal
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.consumption.models import Consumption
from app.consumption.refunds import RefundLink, annotate
from app.core.database import get_db
from app.distribution.models import Distribution
from app.distribution.schemas import Assignment, AssignmentBatch, DistributionPage, DistributionRead
from app.distribution.service import assign, view
from app.identity.access import current_member
from app.identity.models import Membership

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/distribution",
                   tags=["distribution"])


@router.get("", response_model=DistributionPage)
def list_distribution(year: int | None = Query(default=None, ge=2000, le=2200),
                       state: Literal["project", "outside", "unclassified"] | None = None,
                       currency: str | None = Query(default=None, pattern=r"^[A-Z]{3}$"),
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
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(Consumption.accounting_on.desc(), Consumption.id)
                      .offset(offset).limit(limit)).all()
    annotate(db, [item for item, _ in rows])
    return DistributionPage(items=[view(item, link) for item, link in rows], total=total)


@router.put("", response_model=DistributionRead)
def assign_one(payload: Assignment, actor: Membership = Depends(current_member),
                db: Session = Depends(get_db)):
    return assign(db, actor, [payload])[0]


@router.post("/batch", response_model=list[DistributionRead])
def assign_batch(payload: AssignmentBatch, actor: Membership = Depends(current_member),
                  db: Session = Depends(get_db)):
    return assign(db, actor, payload.assignments)
