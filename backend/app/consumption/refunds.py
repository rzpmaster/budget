"""Refund links retain original facts while displaying the remaining expense."""
from decimal import Decimal

from sqlalchemy import ForeignKey, func, select
from sqlalchemy.orm import Mapped, aliased, mapped_column

from app.consumption.models import Consumption
from app.core.database import Base


class RefundLink(Base):
    __tablename__ = "consumption_refund_links"
    refund_id: Mapped[str] = mapped_column(ForeignKey("consumptions.id"), primary_key=True)
    original_id: Mapped[str] = mapped_column(ForeignKey("consumptions.id"), index=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)


def refunded(db, original_id):
    return db.scalar(select(func.coalesce(func.sum(Consumption.amount), 0)).join(
        RefundLink, RefundLink.refund_id == Consumption.id,
    ).where(RefundLink.original_id == original_id, Consumption.deleted_at.is_(None),
            Consumption.status == "confirmed")) or Decimal(0)


def annotate(db, items):
    refund = aliased(Consumption)
    totals = dict(db.execute(select(RefundLink.original_id, func.sum(refund.amount)).join(
        refund, refund.id == RefundLink.refund_id,
    ).where(RefundLink.original_id.in_([item.id for item in items]), refund.deleted_at.is_(None),
            refund.status == "confirmed").group_by(RefundLink.original_id)).all())
    for item in items:
        item.refunded_amount = totals.get(item.id, Decimal(0))
        item.net_amount = item.amount - item.refunded_amount
        item.refund_status = "full" if item.refunded_amount >= item.amount else "partial" if item.refunded_amount else "none"
    return items
