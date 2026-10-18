"""Validated, parameterized consumption filter clauses."""
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased
from app.consumption.refunds import RefundLink
from app.consumption.models import Consumption


class Clause(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: Literal["occurred_on", "accounting_on", "merchant", "description", "source", "amount", "currency", "kind", "status"]
    connector: Literal["and", "or"] | None = None
    operator: Literal["month_eq", "eq", "ne", "contains", "not_contains", "gt", "gte", "lt", "lte", "empty", "not_empty"]
    value: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def validate_value(self):
        text = self.field in ("merchant", "description")
        ordered = self.field in ("occurred_on", "accounting_on", "amount")
        allowed = {"eq", "ne"} | ({"contains", "not_contains", "empty", "not_empty"} if text else set()) | ({"gt", "gte", "lt", "lte"} if ordered else set())
        if self.field in ("occurred_on", "accounting_on"):
            allowed.add("month_eq")
        if self.operator not in allowed:
            raise ValueError("invalid_filter_operator")
        if self.operator in ("empty", "not_empty"):
            return self
        if not self.value.strip():
            raise ValueError("filter_value_required")
        if self.field in ("occurred_on", "accounting_on"):
            if self.operator == "month_eq":
                import re
                if not re.fullmatch(r"\d{4}-\d{2}", self.value):
                    raise ValueError("invalid_filter_month")
                start = date.fromisoformat(self.value + "-01")
                if start.year >= 9999:
                    raise ValueError("invalid_filter_month")
            else:
                date.fromisoformat(self.value)
        elif self.field == "amount":
            try:
                amount = Decimal(self.value)
            except InvalidOperation:
                raise ValueError("invalid_filter_amount") from None
            if not amount.is_finite() or abs(amount) >= Decimal("1000000000000000"):
                raise ValueError("invalid_filter_amount")
        else:
            enums = {"source": {"mail", "manual"}, "kind": {"expense", "refund", "has_refund"}, "status": {"confirmed", "pending", "ignored"}}
            if self.field in enums and self.value not in enums[self.field]:
                raise ValueError("invalid_filter_value")
            if self.field == "currency" and (len(self.value) != 3 or not self.value.isascii() or not self.value.isalpha() or not self.value.isupper()):
                raise ValueError("invalid_filter_currency")
        return self

    def expression(self):
        column = getattr(Consumption, self.field)
        if self.field == "kind" and self.value == "has_refund":
            refund = aliased(Consumption)
            linked = select(RefundLink.refund_id).join(refund, refund.id == RefundLink.refund_id).where(
                RefundLink.original_id == Consumption.id, RefundLink.organization_id == Consumption.organization_id,
                refund.organization_id == Consumption.organization_id, refund.deleted_at.is_(None),
                refund.status == "confirmed", refund.amount > 0).exists()
            expression = and_(Consumption.kind == "expense", linked)
            return ~expression if self.operator == "ne" else expression
        if self.operator == "month_eq":
            start = date.fromisoformat(self.value + "-01")
            end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
            return and_(column >= start, column < end)
        value = date.fromisoformat(self.value) if self.field in ("occurred_on", "accounting_on") else Decimal(self.value) if self.field == "amount" else self.value
        if self.operator == "empty": return column == ""
        if self.operator == "not_empty": return column != ""
        if self.operator == "contains": return column.contains(value, autoescape=True)
        if self.operator == "not_contains": return ~column.contains(value, autoescape=True)
        return {"eq": column.__eq__, "ne": column.__ne__, "gt": column.__gt__, "gte": column.__ge__, "lt": column.__lt__, "lte": column.__le__}[self.operator](value)


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["all", "any"] = "all"
    clauses: list[Clause] = Field(default_factory=list, max_length=20)

    def expression(self):
        groups = []
        current = []
        for index, clause in enumerate(self.clauses):
            connector = clause.connector or ("and" if self.mode == "all" else "or")
            if index and connector == "or":
                groups.append(and_(*current))
                current = []
            current.append(clause.expression())
        if current:
            groups.append(and_(*current))
        return or_(*groups)
