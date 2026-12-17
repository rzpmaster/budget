import json
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pydantic import BaseModel, ValidationError

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.consumption.filters import Filters
from app.consumption.models import Consumption
from app.consumption.refunds import RefundLink, annotate
from app.consumption.events import ConsumptionObserver, consumption_observer
from app.consumption.schemas import ConsumptionInput, ConsumptionCreate, ConsumptionRead, ConsumptionUpdate, ConsumptionStatusUpdate
from app.core.audit import record
from app.core.database import get_db, utc_now
from app.identity.access import administrator, can_edit_consumption, current_member
from app.identity.models import Membership, Organization

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/consumptions",
                   tags=["consumption"])


def find(db: Session, actor: Membership, item_id: str, deleted: bool = False) -> Consumption:
    item = db.scalar(select(Consumption).where(
        Consumption.id == item_id, Consumption.organization_id == actor.organization_id,
        Consumption.deleted_at.is_not(None) if deleted else Consumption.deleted_at.is_(None),
    ))
    if not item:
        raise HTTPException(404, "消费不存在")
    return item


def authorize(actor: Membership, item: Consumption) -> None:
    if not can_edit_consumption(actor, item.created_by):
        raise HTTPException(403, "当前仅有只读权限")


class ConsumptionPage(BaseModel):
    items: list[ConsumptionRead]
    total: int


@router.get("/refund-options", response_model=list[ConsumptionRead])
def refund_options(occurred_on: date | None = None, search: str = Query(default="", max_length=160),
                   currency: str = Query(default="CNY", pattern=r"^[A-Z]{3}$"),
                   actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    query = select(Consumption).where(Consumption.organization_id == actor.organization_id,
        Consumption.deleted_at.is_(None), Consumption.status == "confirmed",
        Consumption.kind == "expense", Consumption.currency == currency)
    if occurred_on is not None:
        query = query.where(Consumption.occurred_on <= occurred_on)
    if search.strip():
        query = query.where(or_(Consumption.merchant.contains(search.strip(), autoescape=True),
                                Consumption.description.contains(search.strip(), autoescape=True)))
    rows = annotate(db, db.scalars(query.order_by(Consumption.occurred_on.desc(), Consumption.id)).all())
    return [row for row in rows if row.net_amount > 0]


@router.get("", response_model=list[ConsumptionRead] | ConsumptionPage)
def list_consumptions(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                            year: int | None = Query(default=None, ge=2000, le=2200),
                            search: str = Query(default="", max_length=160),
                            kind: str | None = Query(default=None, pattern=r"^(expense|refund)$"),
                            filters: str | None = Query(default=None, max_length=16000),
                            paginated: bool = False,
                            actor: Membership = Depends(current_member),
                            db: Session = Depends(get_db)):
    query = select(Consumption).where(
        Consumption.organization_id == actor.organization_id, Consumption.deleted_at.is_(None),
        Consumption.id.not_in(select(RefundLink.refund_id)),
    )
    if filters:
        try:
            parsed_filters = Filters.model_validate_json(filters)
        except (ValidationError, ValueError):
            raise HTTPException(422, "invalid_consumption_filters") from None
        if parsed_filters.clauses:
            query = query.where(parsed_filters.expression())
    if kind:
        query = query.where(Consumption.kind == kind)
    if year is not None:
        query = query.where(Consumption.accounting_on >= date(year, 1, 1),
                            Consumption.accounting_on < date(year + 1, 1, 1))
    if search.strip():
        query = query.where(or_(Consumption.merchant.contains(search.strip(), autoescape=True),
                                Consumption.description.contains(search.strip(), autoescape=True)))
    total = db.scalar(select(func.count()).select_from(query.subquery())) if paginated else None
    items = annotate(db, db.scalars(query.order_by(Consumption.occurred_on.desc(), Consumption.id)
                       .offset(offset).limit(limit)).all())
    return {"items": items, "total": total} if paginated else items


@router.post("", response_model=ConsumptionRead, status_code=201)
def create_consumption(payload: ConsumptionCreate,
                              actor: Membership = Depends(current_member),
                              db: Session = Depends(get_db)):
    organization = db.get(Organization, actor.organization_id)
    occurred_on = payload.occurred_on or datetime.now(ZoneInfo(organization.timezone)).date()
    item = Consumption(organization_id=actor.organization_id, created_by=actor.user_id,
                       **payload.model_dump(exclude={"occurred_on", "currency", "budget_target"}),
                       occurred_on=occurred_on, accounting_on=occurred_on,
                       currency=payload.currency or organization.currency)
    db.add(item)
    db.flush()
    record(db, actor.organization_id, actor.user_id, item.id, "consumption.create",
           after=ConsumptionRead.model_validate(item).model_dump_json())
    if payload.budget_target is not None:
        from app.distribution.schemas import Assignment
        from app.distribution.service import assign
        assign(db, actor, [Assignment(consumption_id=item.id, version=item.version,
            state="project", **payload.budget_target.model_dump(), reason="record_from_budget")])
    else:
        db.commit()
    return item


def change(db: Session, actor: Membership, item: Consumption, version: int,
           values: dict, action: str, observer: ConsumptionObserver) -> Consumption:
    if db.scalar(select(RefundLink.refund_id).where((RefundLink.original_id == item.id) | (RefundLink.refund_id == item.id)).limit(1)):
        raise HTTPException(422, "linked_refund_read_only")
    before = ConsumptionRead.model_validate(item).model_dump_json()
    changed = db.execute(update(Consumption).where(
        Consumption.id == item.id, Consumption.organization_id == actor.organization_id,
        Consumption.version == version,
    ).values(**values, version=Consumption.version + 1).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "记录已被修改，请刷新后重试")
    db.refresh(item)
    try:
        observer(db, actor, item)
    except Exception:
        db.rollback()
        raise
    if "status" in values:
        from app.consumption.mail_parsing import StatementTransaction
        db.execute(update(StatementTransaction).where(StatementTransaction.consumption_id == item.id).values(
            status=values["status"], version=StatementTransaction.version + 1))
    record(db, actor.organization_id, actor.user_id, item.id, action, before=before,
           after=ConsumptionRead.model_validate(item).model_dump_json())
    db.commit()
    return item


@router.put("/{item_id}", response_model=ConsumptionRead)
def edit_consumption(item_id: str, payload: ConsumptionUpdate,
                           actor: Membership = Depends(current_member),
                           observer: ConsumptionObserver = Depends(consumption_observer),
                           db: Session = Depends(get_db)):
    item = find(db, actor, item_id)
    authorize(actor, item)
    values = payload.model_dump(exclude={"version", "currency", "tag_ids"})
    if "occurred_time" not in payload.model_fields_set:
        values.pop("occurred_time", None)
    values["currency"] = payload.currency or item.currency
    values["accounting_on"] = payload.occurred_on
    if payload.tag_ids is not None:
        from sqlalchemy import delete
        from app.distribution.classification import checked_tags, ExpenseTagLink, ExpenseTagOverride
        checked_tags(db, actor.organization_id, payload.tag_ids)
        if item.status != "confirmed" or db.get(RefundLink, item.id):
            raise HTTPException(422, "仅可为已确认的原消费设置标签")
        def update_with_tags(session, member, fact):
            observer(session, member, fact)
            session.execute(delete(ExpenseTagLink).where(ExpenseTagLink.consumption_id == fact.id))
            if not session.get(ExpenseTagOverride, fact.id):
                session.add(ExpenseTagOverride(consumption_id=fact.id))
            session.add_all([ExpenseTagLink(consumption_id=fact.id, tag_id=tag_id) for tag_id in payload.tag_ids])
            record(session, member.organization_id, member.user_id, fact.id, "expense.labels.update",
                   after=json.dumps({"tag_ids": payload.tag_ids}))
        return change(db, actor, item, payload.version, values, "consumption.update", update_with_tags)
    return change(db, actor, item, payload.version, values, "consumption.update", observer)


@router.put("/{item_id}/status", response_model=ConsumptionRead)
def update_status(item_id: str, payload: ConsumptionStatusUpdate,
                  actor: Membership = Depends(current_member),
                  observer: ConsumptionObserver = Depends(consumption_observer),
                  db: Session = Depends(get_db)):
    item = find(db, actor, item_id)
    authorize(actor, item)
    return change(db, actor, item, payload.version, {"status": payload.status},
        "consumption.ignore" if payload.status == "ignored" else "consumption.include", observer)


@router.delete("/{item_id}", status_code=204)
def delete_consumption(item_id: str, version: int = Query(ge=1),
                             actor: Membership = Depends(current_member),
                             observer: ConsumptionObserver = Depends(consumption_observer),
                             db: Session = Depends(get_db)):
    item = find(db, actor, item_id)
    authorize(actor, item)
    change(db, actor, item, version, {"deleted_at": utc_now()}, "consumption.delete", observer)


@router.post("/{item_id}/restore", response_model=ConsumptionRead)
def restore_consumption(item_id: str, version: int = Query(ge=1),
                              actor: Membership = Depends(administrator),
                              observer: ConsumptionObserver = Depends(consumption_observer),
                              db: Session = Depends(get_db)):
    item = find(db, actor, item_id, deleted=True)
    return change(db, actor, item, version, {"deleted_at": None}, "consumption.restore", observer)
