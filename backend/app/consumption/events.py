from typing import Callable

from fastapi import Request
from sqlalchemy.orm import Session

from app.consumption.models import Consumption
from app.identity.models import Membership

ConsumptionObserver = Callable[[Session, Membership, Consumption], None]


def ignore_change(db: Session, actor: Membership, item: Consumption) -> None:
    pass


def consumption_observer(request: Request) -> ConsumptionObserver:
    """The composition root supplies listeners; consumption knows no distribution module."""
    return getattr(request.app.state, "consumption_observer", ignore_change)
