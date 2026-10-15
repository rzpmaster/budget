from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, utc_now


class Distribution(Base):
    """One link per consumption. Absence of a link means unclassified."""

    __tablename__ = "distributions"
    __table_args__ = (
        CheckConstraint("state IN ('project', 'outside')"),
        CheckConstraint("(state = 'project' AND item_id IS NOT NULL) OR "
                        "(state = 'outside' AND item_id IS NULL)"),
    )
    consumption_id: Mapped[str] = mapped_column(ForeignKey("consumptions.id"), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    budget_id: Mapped[str] = mapped_column(ForeignKey("annual_budgets.id"), index=True)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("budget_items.id"), index=True)
    state: Mapped[str] = mapped_column(String(16))
    assigned_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    method: Mapped[str] = mapped_column(String(16), default="manual")
    reason: Mapped[str] = mapped_column(String(1000), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
