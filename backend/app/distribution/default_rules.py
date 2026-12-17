import json
from importlib.resources import files
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record
from app.core.config import settings
from app.distribution.classification import MerchantTagRule, RuleBundle, apply_rule_bundle
from app.identity.models import Membership, Organization


def load_default_rules() -> RuleBundle:
    if settings.default_rules_path:
        return RuleBundle.model_validate_json(
            Path(settings.default_rules_path).read_text(encoding="utf-8")
        )
    return RuleBundle.model_validate_json(
        files("app.distribution").joinpath("default_rules.json").read_text(encoding="utf-8")
    )


def seed_default_rules(db: Session, organization_id: str, actor_id: str):
    if not settings.default_rules_enabled:
        return None
    organization = db.scalar(select(Organization).where(
        Organization.id == organization_id, Organization.deleted_at.is_(None),
    ).with_for_update())
    if organization is None:
        return None
    existing = db.scalar(select(MerchantTagRule.id).where(
        MerchantTagRule.organization_id == organization_id,
        MerchantTagRule.deleted_at.is_(None),
    ).limit(1))
    if existing is not None:
        return None
    result = apply_rule_bundle(db, organization_id, actor_id, load_default_rules())
    record(db, organization_id, actor_id, organization_id, "expense.rules.defaults.seed",
            after=json.dumps(result))
    return result


def seed_existing_organizations(db: Session) -> None:
    if not settings.default_rules_enabled:
        return
    organization_ids = list(db.scalars(select(Organization.id).where(
        Organization.deleted_at.is_(None),
    ).order_by(Organization.id)))
    for organization_id in organization_ids:
        administrator_id = db.scalar(select(Membership.user_id).where(
            Membership.organization_id == organization_id, Membership.role == "admin",
        ).order_by(Membership.user_id).limit(1))
        if administrator_id is not None:
            seed_default_rules(db, organization_id, administrator_id)
