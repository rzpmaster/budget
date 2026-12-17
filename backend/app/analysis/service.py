from collections import defaultdict
from decimal import Decimal

from app.analysis.schemas import (
    BudgetExecution, ItemExecution, TagExecution, MonthlyPoint, Overview, Signal, Totals,
)
from app.budget.schemas import BudgetRead
from app.consumption.models import Consumption
from app.distribution.models import Distribution

ZERO = Decimal(0)


def annual_signal(planned: Decimal | None, actual: Decimal | None) -> Signal:
    if actual is None or planned is None or planned < 0:
        return Signal(code="draft", label="预算尚未定档", icon="pencil")
    if actual > planned:
        return Signal(code="over", label="已超计划", icon="circle-alert")
    if actual == 0:
        return Signal(code="idle", label="未发生", icon="circle-dashed")
    if actual >= planned * Decimal("0.8"):
        return Signal(code="warning", label="接近计划", icon="triangle-alert")
    return Signal(code="normal", label="正常", icon="circle-check")


def monthly_signal(planned: Decimal | None, actual: Decimal | None) -> Signal:
    if actual is None:
        return Signal(code="draft", label="预算尚未定档", icon="pencil")
    if planned is None or planned == 0:
        return Signal(code="unplanned", label="本月未安排", icon="calendar-minus")
    if actual > planned:
        return Signal(code="above", label="超过安排（提示）", icon="clock-alert")
    if actual >= planned * Decimal("0.8"):
        return Signal(code="near", label="接近安排（提示）", icon="clock")
    return Signal(code="below", label="低于安排（提示）", icon="calendar-check")


def usage(planned: Decimal | None, actual: Decimal | None) -> Decimal | None:
    if planned is None or planned <= 0 or actual is None:
        return None
    return (actual / planned * 100).quantize(Decimal("0.1"))


def tag_execution(items: list[ItemExecution], locked: bool):
    planned = None if any(item.planned is None for item in items) else sum((item.planned for item in items), ZERO)
    actual = sum((item.actual or ZERO for item in items), ZERO) if locked else None
    points = []
    for month in range(1, 13):
        members = [item.months[month - 1] for item in items]
        amounts = [point.planned for point in members if point.planned is not None]
        totals = Totals(**{field: sum((getattr(point.totals, field) for point in members), 0)
                          for field in Totals.model_fields})
        points.append(MonthlyPoint(month=month, planned=sum(amounts, ZERO) if amounts else None, totals=totals))
    return planned, actual, points


def increment(totals: Totals, item: Consumption, state: str) -> None:
    signed = -item.amount if item.kind == "refund" else item.amount
    if item.status == "pending":
        totals.pending_count += 1
        totals.pending_net += signed
        return
    if item.status != "confirmed":
        return
    totals.confirmed_count += 1
    if item.kind == "refund":
        totals.refunds += item.amount
    else:
        totals.expenses += item.amount
    totals.net += signed
    setattr(totals, f"{state}_net", getattr(totals, f"{state}_net") + signed)


def calculate(year: int, month: int, currency: str, budget: BudgetRead | None,
              rows: list[tuple[Consumption, Distribution | None]]) -> Overview:
    """Pure Decimal aggregation over one set of scoped consumption facts, no writes."""
    annual = Totals()
    monthly = {value: Totals() for value in range(1, 13)}
    item_totals = defaultdict(Totals)
    item_months = defaultdict(lambda: defaultdict(Totals))
    for item, link in rows:
        state = link.state if link else "unclassified"
        increment(annual, item, state)
        increment(monthly[item.accounting_on.month], item, state)
        if link and link.state == "project" and item.status == "confirmed":
            increment(item_totals[link.item_id], item, "project")
            increment(item_months[link.item_id][item.accounting_on.month], item, "project")

    result = Overview(year=year, month=month, currency=currency, annual=annual,
                      selected_month=monthly[month], budget=None, items=[], months=[])
    planned_by_month = {value: None for value in range(1, 13)}
    if budget is not None:
        locked = budget.status == "locked"
        by_parent = defaultdict(list)
        for item in budget.items:
            by_parent[item.parent_id].append(item)
        root_signals = []
        for item in budget.items:
            leaves = by_parent[item.id] or [item]
            planned_months = {}
            for value in range(1, 13):
                amounts = [allocation.amount for leaf in leaves for allocation in leaf.allocations
                           if allocation.month == value]
                planned_months[value] = sum(amounts, ZERO) if amounts else None
            actual = sum((item_totals[leaf.id].net for leaf in leaves), ZERO) if locked else None
            monthly_actual = sum((item_months[leaf.id][month].net for leaf in leaves), ZERO) if locked else None
            signal = annual_signal(item.effective_amount, actual)
            if item.parent_id is None:
                root_signals.append(signal)
                for value in range(1, 13):
                    if planned_months[value] is not None:
                        planned_by_month[value] = (planned_by_month[value] or ZERO) + planned_months[value]
            trend = []
            for value in range(1, 13):
                totals = Totals()
                if locked:
                    for leaf in leaves:
                        source = item_months[leaf.id][value]
                        for field in Totals.model_fields:
                            setattr(totals, field, getattr(totals, field) + getattr(source, field))
                trend.append(MonthlyPoint(month=value, planned=planned_months[value], totals=totals))
            result.items.append(ItemExecution(
                id=item.id, parent_id=item.parent_id, name=item.name, active=item.active,
                color=item.color, tags=item.tags, planned=item.effective_amount, actual=actual,
                remaining=item.effective_amount - actual if actual is not None else None,
                usage_percent=usage(item.effective_amount, actual), signal=signal,
                monthly_planned=planned_months[month], monthly_actual=monthly_actual,
                monthly_variance=(planned_months[month] - monthly_actual
                                  if monthly_actual is not None and planned_months[month] else None),
                monthly_signal=monthly_signal(planned_months[month], monthly_actual), months=trend,
            ))
        assigned_actual = annual.project_net if locked else None
        result.budget = BudgetExecution(
            id=budget.id, version=budget.version, name=budget.name, status=budget.status,
            planned=budget.total, assigned_actual=assigned_actual,
            remaining=budget.total - assigned_actual if assigned_actual is not None else None,
            usage_percent=usage(budget.total, assigned_actual),
            signal=annual_signal(budget.total, assigned_actual),
            over_count=sum(signal.code == "over" for signal in root_signals),
            warning_count=sum(signal.code == "warning" for signal in root_signals),
        )
    if budget is not None:
        groups = [(tag.id, tag.name, tag.color, [item for item in result.items if any(value.id == tag.id for value in item.tags)])
                  for tag in budget.tags]
        untagged = [item for item in result.items if not item.tags]
        if untagged:
            groups.append(("__untagged__", "未标记", "#899187", untagged))
        for tag_id, name, color, members in groups:
            planned, actual, points = tag_execution(members, budget.status == "locked")
            monthly_planned = points[month - 1].planned
            monthly_actual = points[month - 1].totals.net if budget.status == "locked" else None
            result.tag_items.append(TagExecution(
                id=tag_id, parent_id=None, name=name, color=color, tags=[], active=any(item.active for item in members),
                item_count=len(members), planned=planned, actual=actual,
                remaining=planned - actual if planned is not None and actual is not None else None,
                usage_percent=usage(planned, actual), signal=annual_signal(planned, actual),
                monthly_planned=monthly_planned, monthly_actual=monthly_actual,
                monthly_variance=monthly_planned - monthly_actual if monthly_planned is not None and monthly_actual is not None else None,
                monthly_signal=monthly_signal(monthly_planned, monthly_actual), months=points,
            ))
    result.months = [MonthlyPoint(month=value, planned=planned_by_month[value], totals=monthly[value])
                     for value in range(1, 13)]
    return result


def attach_expense_tag_spending(result, rows, labels, refund_origins):
    """Tag totals follow scoped facts and the original expense's tags for refunds.

    A transaction may have several tags, so tag totals must not be added together.
    """
    from app.analysis.schemas import ExpenseTagSpending

    item_ids = {item.id: {item.id} for item in result.items}
    for item in result.items:
        children = {child.id for child in result.items if child.parent_id == item.id}
        if children:
            item_ids[item.id] = children
    for execution in [*result.items, *result.tag_items]:
        if execution in result.tag_items:
            members = [item for item in result.items if
                       (not item.tags if execution.id == "__untagged__" else
                        any(tag.id == execution.id for tag in item.tags))]
            ids = set().union(*(item_ids[item.id] for item in members)) if members else set()
        else:
            ids = item_ids[execution.id]
        annual, monthly = {}, {}
        for fact, link in rows:
            if not link or link.state != "project" or link.item_id not in ids or fact.status != "confirmed":
                continue
            source_id = refund_origins.get(fact.id, fact.id)
            # Linked refunds always use the original transaction's classification.
            tags = labels.get(source_id, [])
            if not tags:
                tags = [dict(id="__untagged__", name="", color="#899187", version=1)]
            signed = -fact.amount if fact.kind == "refund" else fact.amount
            for tag in tags:
                metadata = tag if isinstance(tag, dict) else tag.model_dump()
                for totals in [annual, monthly] if fact.accounting_on.month == result.month else [annual]:
                    entry = totals.setdefault(metadata["id"], {**metadata, "amount": ZERO, "count": 0})
                    entry["amount"] += signed
                    entry["count"] += fact.kind != "refund"
        order = lambda entry: (-entry["amount"], entry["name"], entry["id"])
        execution.expense_tags = [ExpenseTagSpending(**entry) for entry in sorted(annual.values(), key=order)]
        execution.monthly_expense_tags = [ExpenseTagSpending(**entry) for entry in sorted(monthly.values(), key=order)]
    return result
