from decimal import Decimal

from app.services import status_for


def test_budget_statuses() -> None:
    assert status_for(Decimal(2000), Decimal(1500)) == (Decimal("75.0"), "normal")
    assert status_for(Decimal(2000), Decimal(1700)) == (Decimal("85.0"), "warning")
    assert status_for(Decimal(2000), Decimal(2100)) == (Decimal("105.0"), "over")


def test_zero_budget() -> None:
    assert status_for(Decimal(0), Decimal(0)) == (None, "idle")
    assert status_for(Decimal(0), Decimal(1)) == (None, "over")

