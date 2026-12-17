"""Expense labels and merchant rules suggest destinations; they never move money."""
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column
from typing import Annotated, Literal

from app.budget.models import AnnualBudget, BudgetItem
from app.consumption.models import Consumption
from app.consumption.refunds import RefundLink
from app.core.audit import record
from app.core.database import Base, get_db, new_id, utc_now
from app.identity.access import administrator, can_edit_consumption, current_member
from app.identity.models import Membership
from app.distribution.schemas import ExpenseLabel, BudgetCandidate


RULE_KEYWORD_MAX_LENGTH = 4000
MAX_EXPENSE_TAG_GROUPS = 7
ExpenseTagGroup = Annotated[str, Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")]


class ExpenseTag(Base):
    __tablename__ = "expense_tags"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    color: Mapped[str] = mapped_column(String(7), default="#416d5c")
    group_key: Mapped[str | None] = mapped_column(String(32))
    version: Mapped[int] = mapped_column(default=1)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExpenseTagLayout(Base):
    __tablename__ = "expense_tag_layouts"
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    group_order: Mapped[str] = mapped_column(Text, default="[]")
    version: Mapped[int] = mapped_column(default=1)


class MerchantTagRule(Base):
    __tablename__ = "merchant_tag_rules"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    keyword: Mapped[str] = mapped_column(String(RULE_KEYWORD_MAX_LENGTH))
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


class SharedBudgetRoute(Base):
    __tablename__ = "shared_budget_routes"
    __table_args__ = (UniqueConstraint("organization_id", "item_name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    item_name: Mapped[str] = mapped_column(String(120))
    tag_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    version: Mapped[int] = mapped_column(default=1)


def shared_routes(db, organization_id):
    """Saved shared configuration wins, including intentionally empty routes."""
    routes = {}
    legacy = db.execute(select(BudgetItem.name, BudgetExpenseTag.tag_id).join(
        BudgetExpenseTag, BudgetExpenseTag.item_id == BudgetItem.id).join(AnnualBudget).where(
        AnnualBudget.organization_id == organization_id, BudgetItem.deleted_at.is_(None)))
    for name, tag_id in legacy:
        routes.setdefault(name, set()).add(tag_id)
    saved = list(db.scalars(select(SharedBudgetRoute).where(SharedBudgetRoute.organization_id == organization_id)))
    for route in saved:
        routes[route.item_name] = set(json.loads(route.tag_ids_json))
    return routes, {route.item_name: route for route in saved}


def migrate_shared_routes(db):
    for organization_id in db.scalars(select(AnnualBudget.organization_id).distinct()):
        routes, saved = shared_routes(db, organization_id)
        for name, ids in routes.items():
            if name not in saved:
                db.add(SharedBudgetRoute(organization_id=organization_id, item_name=name,
                                        tag_ids_json=json.dumps(sorted(ids))))
    db.flush()


def save_shared_route(db, actor, name, tag_ids, version):
    checked_tags(db, actor.organization_id, tag_ids)
    if len(set(tag_ids)) != len(tag_ids):
        raise HTTPException(422, "消费标签不能重复")
    route = db.scalar(select(SharedBudgetRoute).where(
        SharedBudgetRoute.organization_id == actor.organization_id, SharedBudgetRoute.item_name == name))
    if route is None:
        if version != 0:
            raise HTTPException(409, "关联配置已修改，请刷新后重试")
        route = SharedBudgetRoute(organization_id=actor.organization_id, item_name=name,
                                 tag_ids_json=json.dumps(sorted(tag_ids)))
        db.add(route)
        db.flush()
    else:
        changed = db.execute(update(SharedBudgetRoute).where(SharedBudgetRoute.id == route.id,
            SharedBudgetRoute.version == version).values(tag_ids_json=json.dumps(sorted(tag_ids)),
            version=SharedBudgetRoute.version + 1))
        if changed.rowcount != 1:
            raise HTTPException(409, "关联配置已修改，请刷新后重试")
        db.refresh(route)
    record(db, actor.organization_id, actor.user_id, route.id, "expense.routing.shared.update",
           after=json.dumps({"item_name": name, "tag_ids": tag_ids}, ensure_ascii=False))
    return route


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TagInput(Input):
    name: str = Field(min_length=1, max_length=120)
    color: str = Field(default="#416d5c", pattern=r"^#[0-9a-fA-F]{6}$")


class TagUpdate(TagInput):
    version: int = Field(ge=1)


class Version(Input):
    version: int = Field(ge=1)


class TagGroupUpdate(Version):
    group_key: ExpenseTagGroup
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


class TagGroupOrderInput(Input):
    version: int = Field(ge=0)
    groups: list[ExpenseTagGroup] = Field(min_length=1)


class TagColorUpdate(Version):
    id: str = Field(min_length=1)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class TagColorsInput(Input):
    items: list[TagColorUpdate] = Field(min_length=1)


class RuleInput(Input):
    keyword: str = Field(min_length=1, max_length=RULE_KEYWORD_MAX_LENGTH)
    match: Literal["contains", "equals"] = "contains"
    tag_id: str
    enabled: bool = True


class RuleUpdate(RuleInput):
    version: int = Field(ge=1)


class MergeRuleRef(Version):
    id: str = Field(min_length=1)


class MergeRulesInput(Input):
    rules: list[MergeRuleRef] = Field(min_length=2, max_length=200)


class AutoMergeRulesInput(Input):
    rules: list[MergeRuleRef]


class RuleBundleTag(Input):
    name: str = Field(min_length=1, max_length=120)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class RuleBundleRule(Input):
    keyword: str = Field(min_length=1, max_length=RULE_KEYWORD_MAX_LENGTH)
    match: Literal["contains", "equals"]
    tag_name: str = Field(min_length=1, max_length=120)
    enabled: bool = True


class RuleBundle(Input):
    format: Literal["merchant-rules"]
    version: Literal[1]
    tags: list[RuleBundleTag] = Field(max_length=500)
    rules: list[RuleBundleRule] = Field(max_length=5000)

    @model_validator(mode="after")
    def validate_tag_references(self):
        names = [tag.name for tag in self.tags]
        if len(names) != len(set(names)):
            raise ValueError("导入文件中的消费标签名称不能重复")
        known_names = set(names)
        if any(rule.tag_name not in known_names for rule in self.rules):
            raise ValueError("商户规则引用了导入文件中不存在的消费标签")
        return self


class LabelsInput(Version):
    consumption_id: str
    tag_ids: list[str] = Field(default_factory=list, max_length=50)
    use_rules: bool = False


class LabelsBatch(Input):
    items: list[LabelsInput] = Field(min_length=1, max_length=200)


class SharedRoutingInput(Input):
    item_name: str = Field(min_length=1, max_length=120)
    version: int = Field(ge=0)
    tag_ids: list[str] = Field(max_length=50)


class RoutingInput(Input):
    budget_version: int = Field(ge=1)
    tag_ids: list[str] = Field(max_length=50)


def tag_read(tag):
    return {"id": tag.id, "name": tag.name, "color": tag.color, "version": tag.version,
            "group_key": tag.group_key}


def tags_for(db, org_id):
    return list(db.scalars(select(ExpenseTag).where(ExpenseTag.organization_id == org_id, ExpenseTag.deleted_at.is_(None)).order_by(ExpenseTag.name)))


def tag_group_order(db, org_id, tags=None):
    tags = tags_for(db, org_id) if tags is None else tags
    layout = db.get(ExpenseTagLayout, org_id)
    order = list(dict.fromkeys([
        *(json.loads(layout.group_order) if layout else []),
        *(tag.group_key for tag in tags if tag.group_key),
    ]))
    return order or (["group-1"] if tags else [])


def first_tag_group_key(db, org_id):
    keys = list(dict.fromkeys(tag.group_key for tag in tags_for(db, org_id) if tag.group_key))
    layout = db.get(ExpenseTagLayout, org_id)
    order = json.loads(layout.group_order) if layout else []
    return next((key for key in order if key in keys), keys[0] if keys else order[0] if order else "group-1")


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
        by_name, _ = shared_routes(db, org_id)
        self.routes = {target.id: by_name.get(target.name, set()) for target in self.targets}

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
def configuration(year: int | None = Query(default=None, ge=2000, le=2200), actor: Membership = Depends(current_member), db: Session = Depends(get_db)):
    tags = tags_for(db, actor.organization_id)
    rules = list(db.scalars(select(MerchantTagRule).where(MerchantTagRule.organization_id == actor.organization_id, MerchantTagRule.deleted_at.is_(None)).order_by(MerchantTagRule.keyword)))
    all_items = list(db.execute(select(BudgetItem, AnnualBudget.year).join(AnnualBudget).where(
        AnnualBudget.organization_id == actor.organization_id, BudgetItem.deleted_at.is_(None))).all())
    by_name, saved = shared_routes(db, actor.organization_id)
    valid_ids = {tag.id for tag in tags}
    names = {item.name for item, _ in all_items} | set(saved)
    routing_targets = [{"name": name, "version": saved[name].version if name in saved else 0,
                        "tag_ids": sorted(by_name.get(name, set()) & valid_ids),
                        "years": sorted({item_year for item, item_year in all_items if item.name == name})}
                       for name in sorted(names)]
    routes = {item.id: sorted(by_name.get(item.name, set()) & valid_ids)
              for item, item_year in all_items if year is None or item_year == year}
    layout = db.get(ExpenseTagLayout, actor.organization_id)
    group_order = tag_group_order(db, actor.organization_id, tags)
    return {"tags": [tag_read(tag) for tag in tags], "rules": [{"id": rule.id, "keyword": rule.keyword, "match": rule.match, "tag_id": rule.tag_id, "enabled": rule.enabled, "version": rule.version} for rule in rules], "routes": routes,
            "routing_targets": routing_targets,
            "group_order": group_order,
            "group_order_version": layout.version if layout else 0}


@router.put("/tag-groups/order")
def reorder_tag_groups(payload: TagGroupOrderInput, actor: Membership = Depends(administrator),
                        db: Session = Depends(get_db)):
    if len(set(payload.groups)) != len(payload.groups):
        raise HTTPException(422, "标签组不能重复")
    try:
        if payload.version == 0:
            db.add(ExpenseTagLayout(organization_id=actor.organization_id,
                                    group_order=json.dumps(payload.groups), version=1))
            db.flush()
        else:
            changed = db.execute(update(ExpenseTagLayout).where(
                ExpenseTagLayout.organization_id == actor.organization_id,
                ExpenseTagLayout.version == payload.version,
            ).values(group_order=json.dumps(payload.groups), version=payload.version + 1))
            if changed.rowcount != 1:
                raise HTTPException(409, "标签组顺序已变化，请刷新后重试")
        record(db, actor.organization_id, actor.user_id, actor.organization_id,
               "expense.tag.groups.reorder", after=payload.model_dump_json())
        db.commit()
        return {"groups": payload.groups, "version": payload.version + 1}
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "标签组顺序已变化，请刷新后重试") from None
    except Exception:
        db.rollback()
        raise


@router.get("/classification/export")
def export_rule_bundle(actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    rules = list(db.scalars(select(MerchantTagRule).where(
        MerchantTagRule.organization_id == actor.organization_id,
        MerchantTagRule.deleted_at.is_(None),
    ).order_by(MerchantTagRule.keyword, MerchantTagRule.id)))
    tag_ids = {rule.tag_id for rule in rules}
    tags = list(db.scalars(select(ExpenseTag).where(
        ExpenseTag.organization_id == actor.organization_id,
        ExpenseTag.deleted_at.is_(None),
        ExpenseTag.id.in_(tag_ids),
    ).order_by(ExpenseTag.name))) if tag_ids else []
    tags_by_id = {tag.id: tag for tag in tags}
    portable_rules = [
        {"keyword": rule.keyword, "match": rule.match, "tag_name": tags_by_id[rule.tag_id].name,
         "enabled": rule.enabled}
        for rule in rules if rule.tag_id in tags_by_id
    ]
    used_names = {rule["tag_name"] for rule in portable_rules}
    return {
        "format": "merchant-rules",
        "version": 1,
        "tags": [{"name": tag.name, "color": tag.color} for tag in tags if tag.name in used_names],
        "rules": portable_rules,
    }


def apply_rule_bundle(db: Session, organization_id: str, actor_id: str, payload: RuleBundle):
    tags_created = tags_reused = rules_created = rules_skipped = 0
    existing_tags = list(db.scalars(select(ExpenseTag).where(
        ExpenseTag.organization_id == organization_id,
    )))
    tags_by_name = {tag.name: tag for tag in existing_tags}
    first_group = first_tag_group_key(db, organization_id)
    imported_tag_ids = {}
    for entry in payload.tags:
        tag = tags_by_name.get(entry.name)
        if tag is None:
            tag = ExpenseTag(organization_id=organization_id, name=entry.name,
                             color=entry.color, group_key=first_group)
            db.add(tag)
            db.flush()
            tags_by_name[tag.name] = tag
            tags_created += 1
            record(db, organization_id, actor_id, tag.id, "expense.tag.import",
                   after=json.dumps({"name": tag.name, "color": tag.color}, ensure_ascii=False))
        else:
            tags_reused += 1
            if tag.deleted_at is not None:
                tag.deleted_at = None
                tag.color = entry.color
                tag.group_key = first_group
                tag.version += 1
                record(db, organization_id, actor_id, tag.id, "expense.tag.restore",
                       after=json.dumps({"name": tag.name, "color": tag.color}, ensure_ascii=False))
        imported_tag_ids[entry.name] = tag.id
    existing_rules = list(db.scalars(select(MerchantTagRule).where(
        MerchantTagRule.organization_id == organization_id,
        MerchantTagRule.deleted_at.is_(None),
    )))
    rule_keys = {(rule.keyword.strip().lower(), rule.match, rule.tag_id, rule.enabled)
                 for rule in existing_rules}
    for entry in payload.rules:
        tag_id = imported_tag_ids[entry.tag_name]
        key = (entry.keyword.strip().lower(), entry.match, tag_id, entry.enabled)
        if key in rule_keys:
            rules_skipped += 1
            continue
        rule = MerchantTagRule(organization_id=organization_id, keyword=entry.keyword,
                               match=entry.match, tag_id=tag_id, enabled=entry.enabled)
        db.add(rule)
        db.flush()
        rule_keys.add(key)
        rules_created += 1
        record(db, organization_id, actor_id, rule.id, "expense.rule.import",
               after=entry.model_dump_json())
    return {"tags_created": tags_created, "tags_reused": tags_reused,
            "rules_created": rules_created, "rules_skipped": rules_skipped}


@router.post("/classification/import")
def import_rule_bundle(payload: RuleBundle, actor: Membership = Depends(administrator),
                       db: Session = Depends(get_db)):
    try:
        result = apply_rule_bundle(db, actor.organization_id, actor.user_id, payload)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "规则导入时配置已变化，请重试") from None
    except Exception:
        db.rollback()
        raise


@router.post("/tags", status_code=201)
def create_tag(payload: TagInput, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    try:
        existing = db.scalar(select(ExpenseTag).where(ExpenseTag.organization_id == actor.organization_id, ExpenseTag.name == payload.name))
        if existing and existing.deleted_at is None:
            raise HTTPException(422, "消费标签名称不能重复")
        tag = existing or ExpenseTag(organization_id=actor.organization_id, name=payload.name)
        tag.group_key = first_tag_group_key(db, actor.organization_id)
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


@router.put("/tags/colors")
def update_tag_colors(payload: TagColorsInput, actor: Membership = Depends(administrator),
                       db: Session = Depends(get_db)):
    if len({entry.id for entry in payload.items}) != len(payload.items):
        raise HTTPException(422, "消费标签不能重复")
    try:
        for entry in sorted(payload.items, key=lambda entry: entry.id):
            tag = lock_config(db, ExpenseTag, actor, entry.id, entry.version)
            tag.color = entry.color
            record(db, actor.organization_id, actor.user_id, tag.id, "expense.tag.color.update",
                   after=json.dumps({"color": tag.color}))
        db.commit()
        return {"updated": len(payload.items)}
    except Exception:
        db.rollback()
        raise


@router.put("/tags/{tag_id}/group")
def move_tag_group(tag_id: str, payload: TagGroupUpdate,
                   actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    try:
        tag = lock_config(db, ExpenseTag, actor, tag_id, payload.version)
        layout = db.get(ExpenseTagLayout, actor.organization_id)
        tags = tags_for(db, actor.organization_id)
        order = tag_group_order(db, actor.organization_id, tags)
        explicit = {item.group_key for item in tags if item.group_key}
        first_group = next((key for key in order if key in explicit), order[0] if order else "group-1")
        current_groups = {item.group_key or first_group for item in tags}
        next_groups = {payload.group_key if item.id == tag.id else item.group_key or first_group for item in tags}
        if len(next_groups) > MAX_EXPENSE_TAG_GROUPS and len(next_groups) > len(current_groups):
            raise HTTPException(422, f"消费标签最多 {MAX_EXPENSE_TAG_GROUPS} 个分组，请先合并已有分组")
        if payload.group_key not in order:
            order.append(payload.group_key)
        if layout is None:
            db.add(ExpenseTagLayout(organization_id=actor.organization_id,
                                    group_order=json.dumps(order), version=1))
            db.flush()
        elif order != json.loads(layout.group_order) or current_groups != next_groups:
            changed = db.execute(update(ExpenseTagLayout).where(
                ExpenseTagLayout.organization_id == actor.organization_id,
                ExpenseTagLayout.version == layout.version,
            ).values(group_order=json.dumps(order), version=layout.version + 1))
            if changed.rowcount != 1:
                raise HTTPException(409, "标签组顺序已变化，请刷新后重试")
        tag.group_key = payload.group_key
        record(db, actor.organization_id, actor.user_id, tag.id, "expense.tag.group.update",
               after=json.dumps({"group_key": tag.group_key, "color": tag.color}))
        db.commit()
        return tag_read(tag)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "标签组顺序已变化，请刷新后重试") from None
    except Exception:
        db.rollback()
        raise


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


def automatic_merge_plan(db, org_id):
    rules = list(db.scalars(select(MerchantTagRule).where(
        MerchantTagRule.organization_id == org_id,
        MerchantTagRule.deleted_at.is_(None),
    ).order_by(MerchantTagRule.keyword, MerchantTagRule.id)))
    active_tags = {tag.id for tag in tags_for(db, org_id)}
    buckets = {}
    for rule in rules:
        if rule.tag_id not in active_tags:
            continue
        exact = rule.keyword.strip().lower() if rule.match == "equals" else ""
        key = (rule.tag_id, rule.match, rule.enabled, exact)
        bins = buckets.setdefault(key, [])
        entry = {"id": rule.id, "version": rule.version, "keyword": rule.keyword}
        for group in bins:
            if rule.match == "equals":
                keyword = group["keyword"]
            else:
                tokens = {}
                for token in (group["keyword"] + " " + rule.keyword).split():
                    tokens.setdefault(token.lower(), token)
                keyword = " ".join(tokens.values())
            if len(keyword) <= RULE_KEYWORD_MAX_LENGTH:
                group["keyword"] = keyword
                group["rules"].append(entry)
                break
        else:
            bins.append({"tag_id": rule.tag_id, "match": rule.match,
                         "enabled": rule.enabled, "keyword": rule.keyword, "rules": [entry]})
    groups = [group for bins in buckets.values() for group in bins if len(group["rules"]) > 1]
    removed = sum(len(group["rules"]) - 1 for group in groups)
    return {"rules": [{"id": rule.id, "version": rule.version} for rule in rules],
            "groups": groups, "before": len(rules), "after": len(rules) - removed}


@router.get("/rules/merge-plan")
def preview_automatic_merge(actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    return automatic_merge_plan(db, actor.organization_id)


@router.post("/rules/merge-auto")
def automatically_merge_rules(payload: AutoMergeRulesInput,
                              actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    try:
        plan = automatic_merge_plan(db, actor.organization_id)
        expected = {entry.id: entry.version for entry in payload.rules}
        actual = {entry["id"]: entry["version"] for entry in plan["rules"]}
        if len(expected) != len(payload.rules) or expected != actual:
            raise HTTPException(409, "规则已变化，请重新预览后合并")
        entries = [entry for group in plan["groups"] for entry in group["rules"]]
        locked = {
            entry["id"]: lock_config(db, MerchantTagRule, actor, entry["id"], entry["version"])
            for entry in sorted(entries, key=lambda entry: entry["id"])
        }
        for group in plan["groups"]:
            target = locked[group["rules"][0]["id"]]
            target.keyword = group["keyword"]
            for entry in group["rules"][1:]:
                locked[entry["id"]].deleted_at = utc_now()
            record(db, actor.organization_id, actor.user_id, target.id, "expense.rule.merge",
                   after=json.dumps({"source_ids": [entry["id"] for entry in group["rules"]],
                                     "keyword": target.keyword}, ensure_ascii=False))
        db.commit()
        return {"before": plan["before"], "after": plan["after"],
                "groups": len(plan["groups"]), "removed": plan["before"] - plan["after"]}
    except Exception:
        db.rollback()
        raise


@router.post("/rules/merge")
def merge_rules(payload: MergeRulesInput, actor: Membership = Depends(administrator),
                db: Session = Depends(get_db)):
    if len({entry.id for entry in payload.rules}) != len(payload.rules):
        raise HTTPException(422, "不能重复选择同一条规则")
    try:
        locked = {
            entry.id: lock_config(db, MerchantTagRule, actor, entry.id, entry.version)
            for entry in sorted(payload.rules, key=lambda entry: entry.id)
        }
        rules = [locked[entry.id] for entry in payload.rules]
        target = rules[0]
        checked_tags(db, actor.organization_id, [target.tag_id])
        if any((rule.tag_id, rule.match, rule.enabled) !=
               (target.tag_id, target.match, target.enabled) for rule in rules):
            raise HTTPException(422, "只能合并相同标签、匹配方式和启用状态的规则")
        if target.match == "equals":
            if len({rule.keyword.strip().lower() for rule in rules}) != 1:
                raise HTTPException(422, "完全匹配只能合并相同关键词的重复规则")
            keyword = target.keyword
        else:
            tokens = {}
            for rule in rules:
                for token in rule.keyword.split():
                    tokens.setdefault(token.lower(), token)
            keyword = " ".join(tokens.values())
        if len(keyword) > RULE_KEYWORD_MAX_LENGTH:
            raise HTTPException(422, f"合并后的关键词超过 {RULE_KEYWORD_MAX_LENGTH} 个字符，请减少所选规则")
        target.keyword = keyword
        for rule in rules[1:]:
            rule.deleted_at = utc_now()
        record(db, actor.organization_id, actor.user_id, target.id, "expense.rule.merge",
               after=json.dumps({"source_ids": [rule.id for rule in rules], "keyword": keyword},
                                ensure_ascii=False))
        db.commit()
        return {"id": target.id, "version": target.version, "merged": len(rules)}
    except Exception:
        db.rollback()
        raise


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


@router.put("/routing")
def configure_shared_route(payload: SharedRoutingInput, actor: Membership = Depends(administrator),
                           db: Session = Depends(get_db)):
    try:
        route = save_shared_route(db, actor, payload.item_name, payload.tag_ids, payload.version)
        db.commit()
        return {"ok": True, "version": route.version}
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "关联配置已修改，请刷新后重试")
    except Exception:
        db.rollback()
        raise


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
        route = db.scalar(select(SharedBudgetRoute).where(SharedBudgetRoute.organization_id == actor.organization_id, SharedBudgetRoute.item_name == item.name))
        save_shared_route(db, actor, item.name, payload.tag_ids, route.version if route else 0)
        db.execute(delete(BudgetExpenseTag).where(BudgetExpenseTag.item_id == item.id))
        db.add_all([BudgetExpenseTag(item_id=item.id, tag_id=tag_id) for tag_id in payload.tag_ids])
        record(db, actor.organization_id, actor.user_id, item.id, "expense.routing.update", after=payload.model_dump_json())
        db.commit()
        return {"ok": True}
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "关联配置已修改，请刷新后重试")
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
