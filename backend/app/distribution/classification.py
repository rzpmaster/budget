"""Expense labels and merchant rules suggest destinations; they never move money."""
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column
from typing import Literal

from app.budget.models import AnnualBudget, BudgetItem
from app.consumption.models import Consumption
from app.consumption.refunds import RefundLink
from app.core.audit import record
from app.core.database import Base, get_db, new_id, utc_now
from app.identity.access import administrator, can_edit_consumption, current_member
from app.identity.models import Membership
from app.distribution.schemas import ExpenseLabel, BudgetCandidate


class ExpenseTag(Base):
    __tablename__ = "expense_tags"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    color: Mapped[str] = mapped_column(String(7), default="#416d5c")
    version: Mapped[int] = mapped_column(default=1)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MerchantTagRule(Base):
    __tablename__ = "merchant_tag_rules"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    keyword: Mapped[str] = mapped_column(String(160))
    match: Mapped[str] = mapped_column(String(16), default="contains")
    tag_id: Mapped[str] = mapped_column(ForeignKey("expense_tags.id"), index=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    version: Mapped[int] = mapped_column(default=1)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExpenseTagOverride(Base):
    __tablename__ = "expense_tag_overrides"
    consumption_id: Mapped[str] = mapped_column(ForeignKey("consumptions.id"), primary_key=True)


class ExpenseTagLink(Base):
    __tablename__ = "expense_tag_links"
    consumption_id: Mapped[str] = mapped_column(ForeignKey("consumptions.id"), primary_key=True)
    tag_id: Mapped[str] = mapped_column(ForeignKey("expense_tags.id"), primary_key=True)


class BudgetExpenseTag(Base):
    __tablename__ = "budget_expense_tags"
    item_id: Mapped[str] = mapped_column(ForeignKey("budget_items.id"), primary_key=True)
    tag_id: Mapped[str] = mapped_column(ForeignKey("expense_tags.id"), primary_key=True)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TagInput(Input):
    name: str = Field(min_length=1, max_length=120)
    color: str = Field(default="#416d5c", pattern=r"^#[0-9a-fA-F]{6}$")


class TagUpdate(TagInput):
    version: int = Field(ge=1)


class Version(Input):
    version: int = Field(ge=1)


class RuleInput(Input):
    keyword: str = Field(min_length=1, max_length=160)
    match: Literal["contains", "equals"] = "contains"
    tag_id: str
    enabled: bool = True


class RuleUpdate(RuleInput):
    version: int = Field(ge=1)


class LabelsInput(Version):
    consumption_id: str
    tag_ids: list[str] = Field(default_factory=list, max_length=50)
    use_rules: bool = False


class LabelsBatch(Input):
    items: list[LabelsInput] = Field(min_length=1, max_length=200)


class RoutingInput(Input):
    budget_version: int = Field(ge=1)
    tag_ids: list[str] = Field(max_length=50)


def tag_read(tag):
    return {"id": tag.id, "name": tag.name, "color": tag.color, "version": tag.version}


def tags_for(db, org_id):
    return list(db.scalars(select(ExpenseTag).where(ExpenseTag.organization_id == org_id, ExpenseTag.deleted_at.is_(None)).order_by(ExpenseTag.name)))


def checked_tags(db, org_id, ids):
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "消费标签不能重复")
    allowed = {tag.id for tag in tags_for(db, org_id)}
    if not set(ids) <= allowed:
        raise HTTPException(422, "消费标签不存在或不属于当前账本")


class Classifier:
    def __init__(self, db, org_id):
        self.db = db
        self.tags = {tag.id: tag for tag in tags_for(db, org_id)}
        self.rules = list(db.scalars(select(MerchantTagRule).where(
            MerchantTagRule.organization_id == org_id, MerchantTagRule.deleted_at.is_(None), MerchantTagRule.enabled.is_(True),
        ).order_by(MerchantTagRule.id)))
        self.budgets = {budget.id: budget for budget in db.scalars(select(AnnualBudget).where(
            AnnualBudget.organization_id == org_id, AnnualBudget.status == "locked",
        ))}
        self.targets = list(db.scalars(select(BudgetItem).where(BudgetItem.budget_id.in_(self.budgets), BudgetItem.active.is_(True), BudgetItem.deleted_at.is_(None))))
        self.routes = {}
        for route in db.scalars(select(BudgetExpenseTag).where(BudgetExpenseTag.item_id.in_([item.id for item in self.targets]))):
            self.routes.setdefault(route.item_id, set()).add(route.tag_id)

    def enrich(self, rows):
        ids = [row.consumption.id for row in rows]
        overrides = set(self.db.scalars(select(ExpenseTagOverride.consumption_id).where(ExpenseTagOverride.consumption_id.in_(ids))))
        manual = {}
        for link in self.db.scalars(select(ExpenseTagLink).where(ExpenseTagLink.consumption_id.in_(ids))):
            if link.tag_id in self.tags:
                manual.setdefault(link.consumption_id, set()).add(link.tag_id)
        for row in rows:
            item = row.consumption
            matching = []
            if item.id in overrides:
                tag_ids = manual.get(item.id, set())
                source = "manual"
            else:
                merchant = item.merchant.strip().lower()
                matching = [rule for rule in self.rules if rule.tag_id in self.tags and
                            (merchant == rule.keyword.strip().lower() or
                             any(merchant == keyword if rule.match == "equals" else keyword in merchant
                                 for keyword in rule.keyword.lower().split()))]
                tag_ids = {rule.tag_id for rule in matching}
                source = "rule" if matching else "none"
            row.tags = [ExpenseLabel(**tag_read(self.tags[tag_id])) for tag_id in sorted(tag_ids, key=lambda value: (self.tags[value].name, value))]
            row.tag_source = source
            row.matched_rule_ids = [rule.id for rule in matching]
            candidates = []
            for target in self.targets:
                budget = self.budgets[target.budget_id]
                shared = self.routes.get(target.id, set()) & tag_ids
                if shared and budget.year == item.accounting_on.year and budget.currency == item.currency:
                    candidates.append({"item_id": target.id, "name": target.name, "tag_ids": sorted(shared)})
            row.candidates = [BudgetCandidate(**value) for value in sorted(candidates, key=lambda value: (-len(value["tag_ids"]), value["name"], value["item_id"]))]
        return rows


router = APIRouter()


@router.get("/classification")
def configuration(year: int = Query(ge=2000, le=2200), actor: Membership = Depends(current_member), db: Session = Depends(get_db)):
    tags = tags_for(db, actor.organization_id)
    rules = list(db.scalars(select(MerchantTagRule).where(MerchantTagRule.organization_id == actor.organization_id, MerchantTagRule.deleted_at.is_(None)).order_by(MerchantTagRule.keyword)))
    items = list(db.scalars(select(BudgetItem).join(AnnualBudget).where(AnnualBudget.organization_id == actor.organization_id, AnnualBudget.year == year, BudgetItem.deleted_at.is_(None))))
    routes = {}
    for link in db.scalars(select(BudgetExpenseTag).where(BudgetExpenseTag.item_id.in_([item.id for item in items]))):
        routes.setdefault(link.item_id, []).append(link.tag_id)
    return {"tags": [tag_read(tag) for tag in tags], "rules": [{"id": rule.id, "keyword": rule.keyword, "match": rule.match, "tag_id": rule.tag_id, "enabled": rule.enabled, "version": rule.version} for rule in rules], "routes": routes}


@router.post("/tags", status_code=201)
def create_tag(payload: TagInput, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    try:
        existing = db.scalar(select(ExpenseTag).where(ExpenseTag.organization_id == actor.organization_id, ExpenseTag.name == payload.name))
        if existing and existing.deleted_at is None:
            raise HTTPException(422, "消费标签名称不能重复")
        tag = existing or ExpenseTag(organization_id=actor.organization_id, name=payload.name)
        if existing:
            tag.deleted_at = None
            tag.version += 1
        tag.color = payload.color
        db.add(tag)
        db.flush()
        record(db, actor.organization_id, actor.user_id, tag.id, "expense.tag.create", after=json.dumps(tag_read(tag), ensure_ascii=False))
        db.commit()
        return tag_read(tag)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "消费标签已变化，请刷新后重试") from None


def lock_config(db, model, actor, identifier, version):
    changed = db.execute(update(model).where(model.id == identifier, model.organization_id == actor.organization_id, model.version == version, model.deleted_at.is_(None)).values(version=model.version + 1).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        existing = db.scalar(select(model.id).where(model.id == identifier, model.organization_id == actor.organization_id, model.deleted_at.is_(None)))
        raise HTTPException(409 if existing else 404, "配置不存在或已修改，请刷新后重试")
    return db.scalar(select(model).where(model.id == identifier).execution_options(populate_existing=True))


@router.put("/tags/{tag_id}")
def update_tag(tag_id: str, payload: TagUpdate, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    try:
        tag = lock_config(db, ExpenseTag, actor, tag_id, payload.version)
        tag.name, tag.color = payload.name, payload.color
        record(db, actor.organization_id, actor.user_id, tag.id, "expense.tag.update")
        db.commit()
        return tag_read(tag)
    except IntegrityError:
        db.rollback()
        raise HTTPException(422, "消费标签名称不能重复") from None


@router.post("/tags/{tag_id}/delete")
def delete_tag(tag_id: str, payload: Version, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    tag = lock_config(db, ExpenseTag, actor, tag_id, payload.version)
    tag.deleted_at = utc_now()
    record(db, actor.organization_id, actor.user_id, tag.id, "expense.tag.delete")
    db.commit()
    return {"ok": True}


@router.post("/rules", status_code=201)
def create_rule(payload: RuleInput, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    checked_tags(db, actor.organization_id, [payload.tag_id])
    rule = MerchantTagRule(organization_id=actor.organization_id, **payload.model_dump())
    db.add(rule)
    db.flush()
    record(db, actor.organization_id, actor.user_id, rule.id, "expense.rule.create", after=payload.model_dump_json())
    db.commit()
    return {"id": rule.id, "version": rule.version}


@router.put("/rules/{rule_id}")
def update_rule(rule_id: str, payload: RuleUpdate, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    checked_tags(db, actor.organization_id, [payload.tag_id])
    rule = lock_config(db, MerchantTagRule, actor, rule_id, payload.version)
    for key, value in payload.model_dump(exclude={"version"}).items():
        setattr(rule, key, value)
    record(db, actor.organization_id, actor.user_id, rule.id, "expense.rule.update", after=payload.model_dump_json())
    db.commit()
    return {"id": rule.id, "version": rule.version}


@router.post("/rules/{rule_id}/delete")
def delete_rule(rule_id: str, payload: Version, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    rule = lock_config(db, MerchantTagRule, actor, rule_id, payload.version)
    rule.deleted_at = utc_now()
    record(db, actor.organization_id, actor.user_id, rule.id, "expense.rule.delete")
    db.commit()
    return {"ok": True}


@router.put("/routing/{item_id}")
def configure_route(item_id: str, payload: RoutingInput, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    try:
        checked_tags(db, actor.organization_id, payload.tag_ids)
        item = db.scalar(select(BudgetItem).join(AnnualBudget).where(BudgetItem.id == item_id, BudgetItem.deleted_at.is_(None), AnnualBudget.organization_id == actor.organization_id))
        if not item:
            raise HTTPException(404, "预算项目不存在")
        changed = db.execute(update(AnnualBudget).where(AnnualBudget.id == item.budget_id, AnnualBudget.organization_id == actor.organization_id, AnnualBudget.version == payload.budget_version).values(version=AnnualBudget.version + 1))
        if changed.rowcount != 1:
            raise HTTPException(409, "预算已修改，请刷新后重试")
        db.execute(delete(BudgetExpenseTag).where(BudgetExpenseTag.item_id == item.id))
        db.add_all([BudgetExpenseTag(item_id=item.id, tag_id=tag_id) for tag_id in payload.tag_ids])
        record(db, actor.organization_id, actor.user_id, item.id, "expense.routing.update", after=payload.model_dump_json())
        db.commit()
        return {"ok": True}
    except Exception:
        db.rollback()
        raise


@router.put("/labels")
def label_consumptions(payload: LabelsBatch, actor: Membership = Depends(current_member), db: Session = Depends(get_db)):
    try:
        if len({item.consumption_id for item in payload.items}) != len(payload.items):
            raise HTTPException(422, "同一笔消费不能重复出现")
        for request in sorted(payload.items, key=lambda value: value.consumption_id):
            checked_tags(db, actor.organization_id, request.tag_ids)
            if request.use_rules and request.tag_ids:
                raise HTTPException(422, "恢复规则时不能同时指定手工标签")
            item = db.scalar(select(Consumption).where(Consumption.id == request.consumption_id, Consumption.organization_id == actor.organization_id, Consumption.deleted_at.is_(None)))
            if not item:
                raise HTTPException(404, "消费不存在")
            if not can_edit_consumption(actor, item.created_by):
                raise HTTPException(403, "当前仅有只读权限")
            if item.status != "confirmed" or db.get(RefundLink, item.id):
                raise HTTPException(422, "仅可为已确认的原消费设置标签，关联退款跟随原消费")
            changed = db.execute(update(Consumption).where(Consumption.id == item.id, Consumption.version == request.version, Consumption.deleted_at.is_(None)).values(version=Consumption.version + 1))
            if changed.rowcount != 1:
                raise HTTPException(409, "消费已修改，请刷新后重试")
            db.execute(delete(ExpenseTagLink).where(ExpenseTagLink.consumption_id == item.id))
            override = db.get(ExpenseTagOverride, item.id)
            if request.use_rules:
                if override:
                    db.delete(override)
            else:
                if not override:
                    db.add(ExpenseTagOverride(consumption_id=item.id))
                db.add_all([ExpenseTagLink(consumption_id=item.id, tag_id=tag_id) for tag_id in request.tag_ids])
            record(db, actor.organization_id, actor.user_id, item.id, "expense.labels.update", after=request.model_dump_json())
        db.commit()
        return {"updated": len(payload.items)}
    except Exception:
        db.rollback()
        raise
