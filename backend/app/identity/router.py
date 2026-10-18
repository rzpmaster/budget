import hashlib
import hmac
import secrets
import urllib.request
from datetime import timedelta, UTC
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record
from app.core.config import settings
from app.core.database import get_db, utc_now
from app.identity.access import (
    COOKIE_NAME, administrator, check_origin, current_user, digest,
)
from app.identity.models import LoginSession, Membership, Organization, User, Invitation

router = APIRouter(prefix="/api/v1", tags=["identity"])


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=200)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if value.count("@") != 1 or any(char.isspace() for char in value):
            raise ValueError("请输入有效邮箱")
        local, domain = value.split("@")
        if not local or not domain or "." not in domain:
            raise ValueError("请输入有效邮箱")
        return value


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    result = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000)
    return f"{salt}:{result.hex()}"


def issue_session(db: Session, user: User, response: Response) -> dict:
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(token_hash=digest(token), user_id=user.id,
                        expires_at=utc_now() + timedelta(hours=12)))
    db.commit()
    response.set_cookie(COOKIE_NAME, token, max_age=43200, httponly=True,
                        samesite="lax", secure=settings.secure_cookies)
    return {"id": user.id, "email": user.email}


@router.post("/auth/register", status_code=201)
def register(payload: Credentials, request: Request, response: Response,
                   db: Session = Depends(get_db)):
    check_origin(request)
    user = User(email=payload.email, password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "邮箱已注册") from None
    return issue_session(db, user, response)


@router.post("/auth/login")
def login(payload: Credentials, request: Request, response: Response,
                db: Session = Depends(get_db)):
    check_origin(request)
    user = db.scalar(select(User).where(User.email == payload.email))
    stored = user.password_hash if user else hash_password("invalid-credentials")
    candidate = hash_password(payload.password, stored.split(":")[0])
    if not user or not hmac.compare_digest(stored, candidate):
        raise HTTPException(401, "邮箱或密码错误")
    return issue_session(db, user, response)


@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "email": user.email}


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    login = db.get(LoginSession, digest(request.cookies.get(COOKIE_NAME, "")))
    db.delete(login)
    db.commit()
    response.delete_cookie(COOKIE_NAME)


class OrganizationInput(BaseModel):
    name: str = Field(min_length=1, max_length=120, pattern=r"\S")


@router.post("/organizations", status_code=201)
def create_organization(payload: OrganizationInput, user: User = Depends(current_user),
                              db: Session = Depends(get_db)):
    organization = Organization(name=payload.name.strip())
    db.add(organization)
    db.flush()
    db.add(Membership(organization_id=organization.id, user_id=user.id, role="admin"))
    record(db, organization.id, user.id, organization.id, "organization.create")
    from app.distribution.default_rules import seed_default_rules
    seed_default_rules(db, organization.id, user.id)
    db.commit()
    return {"id": organization.id, "name": organization.name, "role": "admin",
            "currency": organization.currency, "timezone": organization.timezone}


@router.get("/organizations")
def organizations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Organization, Membership).join(
        Membership, Membership.organization_id == Organization.id,
    ).where(Membership.user_id == user.id, Organization.deleted_at.is_(None))).all()
    return [{"id": org.id, "name": org.name, "currency": org.currency,
             "timezone": org.timezone, "role": membership.role,
             "consumption_access": membership.consumption_access} for org, membership in rows]


class TimezoneInput(BaseModel):
    timezone: str = Field(max_length=64)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("invalid_timezone") from None
        return value


@router.get("/organizations/{organization_id}/timezones")
def timezones(actor: Membership = Depends(administrator)):
    from zoneinfo import available_timezones
    return sorted(available_timezones())


@router.put("/organizations/{organization_id}/timezone")
def update_timezone(payload: TimezoneInput, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    from app.consumption.automatic import AutomaticItem
    from app.consumption.mailbox_jobs import MailboxPolling, MailboxSchedule, next_run, DEFAULT_CRON
    db.execute(update(Organization).where(Organization.id == actor.organization_id).values(name=Organization.name))
    organization = db.get(Organization, actor.organization_id)
    before = organization.timezone
    organization.timezone = payload.timezone
    now = utc_now()
    for item in db.scalars(select(AutomaticItem).where(AutomaticItem.organization_id == actor.organization_id, AutomaticItem.deleted_at.is_(None))):
        item.next_run_at = next_run(item.cron, payload.timezone, now) if item.enabled else None
    polling = db.get(MailboxPolling, actor.organization_id)
    if polling:
        schedule = db.get(MailboxSchedule, actor.organization_id)
        polling.next_run_at = next_run(schedule.cron if schedule else DEFAULT_CRON, payload.timezone, now) if polling.enabled else None
    record(db, actor.organization_id, actor.user_id, organization.id, "organization.timezone", before=before, after=payload.timezone)
    db.commit()
    return {"timezone": organization.timezone}


def trigger_container_update() -> None:
    if not settings.updater_url or not settings.updater_token:
        return
    request = urllib.request.Request(
        settings.updater_url,
        method="POST",
        headers={"Authorization": f"Bearer {settings.updater_token.get_secret_value()}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10):
            pass
    except Exception:
        pass


@router.post("/organizations/{organization_id}/system/update", status_code=202)
def update_application(background_tasks: BackgroundTasks, actor: Membership = Depends(administrator),
                       db: Session = Depends(get_db)):
    if not settings.updater_url or not settings.updater_token:
        raise HTTPException(503, "应用更新未配置")
    record(db, actor.organization_id, actor.user_id, actor.organization_id, "system.update")
    db.commit()
    background_tasks.add_task(trigger_container_update)
    return {"status": "updating"}


class AccessInput(BaseModel):
    consumption_access: Literal["read_only", "edit"]


@router.get("/organizations/{organization_id}/members")
def members(actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    rows = db.execute(select(Membership, User.email).join(
        User, User.id == Membership.user_id,
    ).where(Membership.organization_id == actor.organization_id).order_by(User.email)).all()
    return [{"user_id": member.user_id, "email": email, "role": member.role,
             "consumption_access": member.consumption_access} for member, email in rows]


@router.put("/organizations/{organization_id}/members/{user_id}/consumption-access")
def set_access(user_id: str, payload: AccessInput,
                     actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    member = db.get(Membership, (actor.organization_id, user_id))
    if not member:
        raise HTTPException(404, "成员不存在")
    before = member.consumption_access
    member.consumption_access = payload.consumption_access
    record(db, actor.organization_id, actor.user_id, user_id, "membership.access",
           before=before, after=payload.model_dump_json())
    db.commit()
    return {"user_id": member.user_id, "consumption_access": member.consumption_access}


@router.put("/organizations/{organization_id}")
def rename_organization(payload: OrganizationInput, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    organization = db.get(Organization, actor.organization_id)
    before = organization.name
    organization.name = payload.name.strip()
    record(db, actor.organization_id, actor.user_id, organization.id, "organization.rename", before=before, after=organization.name)
    db.commit()
    return {"id": organization.id, "name": organization.name}


class DeleteOrganizationInput(BaseModel):
    confirmation: str = Field(max_length=120)


@router.delete("/organizations/{organization_id}", status_code=204)
def delete_organization(payload: DeleteOrganizationInput, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    from app.consumption.automatic import AutomaticItem
    from app.consumption.mailbox_jobs import MailboxPolling, MailboxSchedule
    db.execute(update(Organization).where(Organization.id == actor.organization_id).values(name=Organization.name))
    organization = db.get(Organization, actor.organization_id)
    if payload.confirmation != organization.name:
        raise HTTPException(422, "ledger_confirmation_mismatch")
    organization.deleted_at = utc_now()
    db.execute(update(AutomaticItem).where(AutomaticItem.organization_id == actor.organization_id).values(
        enabled=False, requested=False, next_run_at=None, lease_until=None, lease_token=None, version=AutomaticItem.version + 1))
    db.execute(update(MailboxPolling).where(MailboxPolling.organization_id == actor.organization_id).values(enabled=False, next_run_at=None, lease_until=None, lease_token=None))
    from app.consumption.mailbox import MailboxConnection
    db.execute(update(MailboxConnection).where(MailboxConnection.organization_id == actor.organization_id).values(version=MailboxConnection.version + 1))
    db.execute(update(MailboxSchedule).where(MailboxSchedule.organization_id == actor.organization_id).values(requested=False))
    record(db, actor.organization_id, actor.user_id, organization.id, "organization.delete")
    db.commit()


class InvitationInput(BaseModel):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value):
        return Credentials.normalize_email(value)


@router.post("/organizations/{organization_id}/invitations", status_code=201)
def invite_member(payload: InvitationInput, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    token = secrets.token_urlsafe(32)
    invitation = Invitation(organization_id=actor.organization_id, email=payload.email,
        token_hash=digest(token), invited_by=actor.user_id, expires_at=utc_now() + timedelta(days=7))
    db.add(invitation)
    db.flush()
    record(db, actor.organization_id, actor.user_id, invitation.id, "membership.invite")
    db.commit()
    return {"token": token, "email": invitation.email, "expires_at": invitation.expires_at}


class AcceptInvitationInput(BaseModel):
    token: str = Field(min_length=20, max_length=200)


@router.post("/invitations/accept")
def accept_invitation(payload: AcceptInvitationInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    invitation = db.scalar(select(Invitation).where(Invitation.token_hash == digest(payload.token)))
    if not invitation or invitation.email != user.email or invitation.expires_at.replace(tzinfo=UTC) <= utc_now():
        raise HTTPException(422, "invalid_invitation")
    organization = db.get(Organization, invitation.organization_id)
    if not organization or organization.deleted_at is not None:
        raise HTTPException(422, "invalid_invitation")
    locked = db.execute(update(Organization).where(Organization.id == organization.id, Organization.deleted_at.is_(None)).values(name=Organization.name))
    if locked.rowcount != 1:
        raise HTTPException(422, "invalid_invitation")
    if invitation.accepted_at is not None:
        raise HTTPException(409, "invitation_used")
    member = db.get(Membership, (organization.id, user.id))
    if not member:
        db.add(Membership(organization_id=organization.id, user_id=user.id, role="member", consumption_access="read_only"))
    changed = db.execute(update(Invitation).where(Invitation.id == invitation.id, Invitation.accepted_at.is_(None)).values(accepted_at=utc_now()))
    if changed.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "invitation_used")
    record(db, organization.id, user.id, invitation.id, "membership.invitation.accept")
    db.commit()
    return {"organization_id": organization.id}
