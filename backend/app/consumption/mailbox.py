"""Organization-scoped QQ mailbox configuration; fetching/parsing is a separate increment."""
from pathlib import Path
from datetime import date, timedelta, UTC
import hmac
import json
import os
import re

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.audit import record
from app.core.config import settings
from app.core.database import Base, get_db
from app.identity.access import administrator
from app.identity.models import Membership, Organization
from app.core.database import utc_now
from app.consumption.mailbox_jobs import MailboxPolling, MailboxMessage, MailboxSchedule, DEFAULT_CRON, next_run, sender_rules, test_connection, poll_one
from sqlalchemy import func, select, update


class MailboxConnection(Base):
    __tablename__ = "mailbox_connections"
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    email: Mapped[str] = mapped_column(String(254))
    encrypted_code: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(default=1)


def cipher() -> Fernet:
    configured = os.environ.get("MAILBOX_ENCRYPTION_KEY") or (
        settings.mailbox_encryption_key.get_secret_value() if settings.mailbox_encryption_key else None
    )
    if configured:
        return Fernet(configured.encode())
    # Persist independently of the database; never return or commit the key.
    path = Path(__file__).resolve().parents[2] / ".mailbox.key"
    try:
        with path.open("xb") as handle:
            os.chmod(path, 0o600)
            handle.write(Fernet.generate_key())
    except FileExistsError:
        pass
    return Fernet(path.read_bytes())


class SenderRule(BaseModel):
    address: str = Field(max_length=254)
    note: str = Field(default="", max_length=200)


class MailboxInput(BaseModel):
    email: str = Field(max_length=254)
    authorization_code: SecretStr | None = None
    version: int = Field(ge=0)
    polling_enabled: bool | None = None
    interval_minutes: int | None = Field(default=None, ge=5, le=1440)
    cron: str | None = Field(default=None, max_length=120)
    senders: list[SenderRule | str] | None = Field(default=None, max_length=50)
    since: date | None = None

    @field_validator("senders")
    @classmethod
    def sender_addresses(cls, value):
        if value is None:
            return None
        rules = []
        seen = set()
        for item in value:
            address = (item if isinstance(item, str) else item.address).strip().lower()
            note = "" if isinstance(item, str) else item.note.strip()
            if not re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,63}", address):
                raise ValueError("发件人须填写完整邮箱地址")
            if address in seen:
                raise ValueError("sender_duplicate")
            seen.add(address)
            rules.append({"address": address, "note": note})
        return rules

    @field_validator("cron")
    @classmethod
    def cron_expression(cls, value):
        if value is not None:
            value = " ".join(value.split())
            try:
                if len(value.split()) != 5:
                    raise ValueError()
                next_run(value, "UTC")
            except (ValueError, KeyError):
                raise ValueError("invalid_cron") from None
        return value

    @field_validator("email")
    @classmethod
    def qq_address(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9._+-]+@qq\.com", value):
            raise ValueError("请输入 QQ 邮箱地址（@qq.com）")
        return value

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/mailbox", tags=["mailbox"])


def public(connection: MailboxConnection | None, options=None, pending=0, schedule=None):
    def timestamp(value):
        return value.replace(tzinfo=UTC).isoformat() if value else None
    return {"email": connection.email if connection else "", "configured": bool(connection),
            "version": connection.version if connection else 0,
            "host": "imap.qq.com", "port": 993, "tls": True,
            "status": "connected" if options and options.verified_at else "configured_unverified" if connection else "not_configured",
            "sync_available": True, "parsing_available": False,
            "polling_enabled": options.enabled if options else False,
            "interval_minutes": options.interval_minutes if options else 30,
            "cron": schedule.cron if schedule else DEFAULT_CRON,
            "queued": bool(schedule and schedule.requested),
            "running": bool(options and options.lease_until and options.lease_until.replace(tzinfo=UTC) > utc_now()),
            "senders": sender_rules(options.senders_json) if options else [],
            "since": options.since if options else utc_now().date() - timedelta(days=90),
            "verified_at": timestamp(options.verified_at) if options else None,
            "verification_result": options.verification_result if options else "unverified",
            "last_run_at": timestamp(options.last_run_at) if options else None,
            "next_run_at": timestamp(options.next_run_at) if options else None,
            "last_result": options.last_result if options else "never",
            "last_imported": options.last_imported if options else 0,
            "pending_messages": pending}


def snapshot(db, organization_id):
    pending = db.scalar(select(func.count()).select_from(MailboxMessage).where(
        MailboxMessage.organization_id == organization_id, MailboxMessage.status == "pending_parse",
    ))
    return public(db.get(MailboxConnection, organization_id),
                  db.get(MailboxPolling, organization_id), pending, db.get(MailboxSchedule, organization_id))


@router.get("")
def read_mailbox(actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    return snapshot(db, actor.organization_id)


@router.put("")
def save_mailbox(payload: MailboxInput, actor: Membership = Depends(administrator),
                 db: Session = Depends(get_db)):
    connection = db.get(MailboxConnection, actor.organization_id)
    code = payload.authorization_code.get_secret_value().strip() if payload.authorization_code else ""
    if code and not 8 <= len(code) <= 256:
        raise HTTPException(422, "请填写有效的独立邮箱授权码")
    if not connection and not code:
        raise HTTPException(422, "首次配置必须填写邮箱授权码")
    if connection and connection.email != payload.email and not code:
        raise HTTPException(422, "更换邮箱时必须重新填写授权码")
    options = db.get(MailboxPolling, actor.organization_id)
    senders = payload.senders if payload.senders is not None else sender_rules(options.senders_json) if options else []
    enabled = payload.polling_enabled if payload.polling_enabled is not None else options.enabled if options else False
    if enabled and not senders:
        raise HTTPException(422, "启用定时拉取前请至少配置一个发件人")
    values = {"email": payload.email}
    if code:
        values["encrypted_code"] = cipher().encrypt(code.encode()).decode()
    if connection:
        result = db.execute(update(MailboxConnection).where(
            MailboxConnection.organization_id == actor.organization_id,
            MailboxConnection.version == payload.version,
        ).values(**values, version=payload.version + 1))
        if result.rowcount != 1:
            raise HTTPException(409, "邮箱配置已更新，请刷新后重试")
    else:
        if payload.version != 0:
            raise HTTPException(409, "邮箱配置已变化，请刷新后重试")
        from sqlalchemy.exc import IntegrityError
        connection = MailboxConnection(organization_id=actor.organization_id, **values)
        db.add(connection)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "邮箱配置已更新，请刷新后重试") from None
    if not options:
        options = MailboxPolling(organization_id=actor.organization_id,
                                 since=utc_now().date() - timedelta(days=90))
        db.add(options)
    options.enabled = enabled
    options.senders_json = json.dumps(senders)
    options.interval_minutes = payload.interval_minutes or options.interval_minutes or 30
    options.since = payload.since or options.since
    schedule = db.get(MailboxSchedule, actor.organization_id)
    if not schedule:
        schedule = MailboxSchedule(organization_id=actor.organization_id, cron=DEFAULT_CRON)
        db.add(schedule)
    schedule.cron = payload.cron or schedule.cron
    schedule.requested = False
    options.next_run_at = next_run(schedule.cron, db.get(Organization, actor.organization_id).timezone) if enabled else None
    options.lease_until = None
    options.lease_token = None
    if code or not connection or connection.email != payload.email:
        options.verified_at = None
        options.verification_result = "unverified"
    record(db, actor.organization_id, actor.user_id, actor.organization_id, "mailbox.configure")
    db.commit()
    return snapshot(db, actor.organization_id)


@router.post("/test")
def verify_mailbox(payload: MailboxInput, actor: Membership = Depends(administrator),
                   db: Session = Depends(get_db)):
    connection = db.get(MailboxConnection, actor.organization_id)
    if payload.version != (connection.version if connection else 0):
        raise HTTPException(409, "邮箱配置已更新，请刷新后重试")
    supplied = payload.authorization_code.get_secret_value().strip() if payload.authorization_code else ""
    stored = None
    if connection:
        try:
            stored = cipher().decrypt(connection.encrypted_code.encode()).decode()
        except (InvalidToken, ValueError):
            if not supplied:
                raise HTTPException(422, "decryption_failed") from None
    code = supplied or (stored if connection and connection.email == payload.email else None)
    if not code or not 8 <= len(code) <= 256:
        raise HTTPException(422, "请填写有效的独立邮箱授权码")
    # Release the read transaction before performing network I/O.
    db.rollback()
    outcome = test_connection(payload.email, code)
    if connection and payload.email == connection.email and stored and hmac.compare_digest(code, stored):
        protected = db.execute(update(MailboxConnection).where(
            MailboxConnection.organization_id == actor.organization_id,
            MailboxConnection.version == payload.version,
        ).values(version=payload.version))
        if protected.rowcount == 1:
            options = db.get(MailboxPolling, actor.organization_id)
            if not options:
                options = MailboxPolling(organization_id=actor.organization_id,
                                         since=utc_now().date() - timedelta(days=90))
                db.add(options)
            options.verification_result = outcome
            options.verified_at = utc_now() if outcome == "connected" else None
        db.commit()
    return {"ok": outcome == "connected", "result": outcome}


class PullRequest(BaseModel):
    version: int = Field(ge=1)


@router.post("/pull", status_code=202)
def pull_now(payload: PullRequest, background_tasks: BackgroundTasks, actor: Membership = Depends(administrator), db: Session = Depends(get_db)):
    protected = db.execute(update(MailboxConnection).where(
        MailboxConnection.organization_id == actor.organization_id,
        MailboxConnection.version == payload.version,
    ).values(version=payload.version))
    if protected.rowcount != 1:
        raise HTTPException(409, "邮箱配置已更新，请刷新后重试")
    options = db.get(MailboxPolling, actor.organization_id)
    if not options or not sender_rules(options.senders_json):
        raise HTTPException(422, "senders_required")
    schedule = db.get(MailboxSchedule, actor.organization_id)
    if (schedule and schedule.requested) or (options.lease_until and options.lease_until.replace(tzinfo=UTC) > utc_now()):
        raise HTTPException(409, "pull_busy")
    if not schedule:
        schedule = MailboxSchedule(organization_id=actor.organization_id, cron=DEFAULT_CRON)
        db.add(schedule)
    schedule.requested = True
    background_tasks.add_task(poll_one, actor.organization_id)
    record(db, actor.organization_id, actor.user_id, actor.organization_id, "mailbox.pull")
    db.commit()
    return snapshot(db, actor.organization_id)
