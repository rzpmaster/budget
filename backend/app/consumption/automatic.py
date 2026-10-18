"""Independent mailbox transport and bank parsing configuration per automatic item."""
import imaplib
import json
from contextlib import suppress
from datetime import UTC, datetime, timedelta, date
from zoneinfo import ZoneInfo
import calendar
from typing import Literal

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import Field
from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func, or_, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.consumption.mailbox import MailboxConnection, MailboxInput, cipher
from app.consumption.mailbox_jobs import (
    DEFAULT_CRON,
    MailboxMessage,
    MailboxPolling,
    MailboxSchedule,
    failure_code,
    next_run,
    open_mailbox,
    read_messages,
    sender_rules,
)
from app.core.audit import record
from app.core.database import Base, SessionLocal, get_db, new_id, utc_now
from app.identity.access import administrator
from app.identity.models import Membership, Organization

# Transport does not know bank types. Bank defaults do not know mailbox servers.
MAIL_PROVIDERS = {"qq": {"host": "imap.qq.com", "port": 993, "open": open_mailbox}}
BANKS = {"cmb": {"parser": "cmb_html_statement", "senders": [{"address": "ccsvc@message.cmbchina.com", "note": "CMB"}]}}


class AutomaticItem(Base):
    __tablename__ = "automatic_bookkeeping_items"
    __table_args__ = (UniqueConstraint("organization_id", "email", "provider", "bank"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    bank: Mapped[str] = mapped_column(String(30))
    email: Mapped[str] = mapped_column(String(254))
    encrypted_code: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(default=1)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recent_only: Mapped[bool] = mapped_column(default=True, server_default="true")
    enabled: Mapped[bool] = mapped_column(default=False)
    cron: Mapped[str] = mapped_column(String(120), default=DEFAULT_CRON)
    senders_json: Mapped[str] = mapped_column(Text, default="[]")
    requested: Mapped[bool] = mapped_column(default=False)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_result: Mapped[str] = mapped_column(String(40), default="never")
    last_imported: Mapped[int] = mapped_column(default=0)
    verification_result: Mapped[str] = mapped_column(String(40), default="unverified")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[str | None] = mapped_column(String(36))


class AutomaticMailSource(Base):
    __tablename__ = "automatic_mail_sources"
    message_id: Mapped[str] = mapped_column(ForeignKey("mailbox_messages.id"), primary_key=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("automatic_bookkeeping_items.id"))
    bank: Mapped[str] = mapped_column(String(30))


class LegacyAutomaticMigration(Base):
    __tablename__ = "legacy_automatic_migrations"
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("automatic_bookkeeping_items.id"))


class AutomaticInput(MailboxInput):
    recent_only: bool = True
    provider: Literal["qq"]
    bank: Literal["cmb"]
    cron: str = Field(default=DEFAULT_CRON, max_length=120)


def public_item(item, db):
    mailbox_scope = (MailboxMessage.organization_id == item.organization_id, MailboxMessage.mailbox_email == item.email, MailboxMessage.status != "deleted")
    total = db.scalar(select(func.count()).select_from(MailboxMessage).where(*mailbox_scope))
    pending = db.scalar(select(func.count()).select_from(MailboxMessage).where(*mailbox_scope,
        MailboxMessage.status.in_(["pending_parse", "parse_queued", "parsing"])))
    succeeded = db.scalar(select(func.count()).select_from(MailboxMessage).where(*mailbox_scope, MailboxMessage.status.in_(["parsed", "needs_review"])))
    failed = total - pending - succeeded
    timestamp = lambda value: value.replace(tzinfo=UTC).isoformat() if value else None
    return {"id": item.id, "provider": item.provider, "bank": item.bank, "email": item.email,
        "recent_only": item.recent_only, "configured": True, "version": item.version, "polling_enabled": item.enabled, "cron": item.cron,
        "senders": sender_rules(item.senders_json), "queued": item.requested,
        "running": bool(item.lease_until and item.lease_until.replace(tzinfo=UTC) > utc_now()),
        "verified_at": timestamp(item.verified_at), "verification_result": item.verification_result,
        "last_run_at": timestamp(item.last_run_at), "next_run_at": timestamp(item.next_run_at),
        "last_result": item.last_result, "last_imported": item.last_imported, "pending_messages": pending, "total_messages": total, "parsed_messages": succeeded, "failed_messages": failed}


ADMIN = Depends(administrator)
DATABASE = Depends(get_db)
router = APIRouter(prefix="/api/v1/organizations/{organization_id}/automatic-bookkeeping", tags=["automatic-bookkeeping"])


def find(db, actor, item_id):
    item = db.get(AutomaticItem, item_id)
    if not item or item.organization_id != actor.organization_id or item.deleted_at is not None:
        raise HTTPException(404, "automatic_item_not_found")
    return item


@router.get("/options")
def options(actor: Membership = ADMIN):
    return {"providers": [{"id": key, "host": value["host"], "port": value["port"]} for key, value in MAIL_PROVIDERS.items()],
            "banks": [{"id": key, "senders": value["senders"]} for key, value in BANKS.items()], "cron": DEFAULT_CRON}


@router.get("")
def list_items(actor: Membership = ADMIN, db: Session = DATABASE):
    return [public_item(item, db) for item in db.scalars(select(AutomaticItem).where(
        AutomaticItem.organization_id == actor.organization_id, AutomaticItem.deleted_at.is_(None)).order_by(AutomaticItem.id))]


@router.get("/{item_id}")
def read_item(item_id: str, actor: Membership = ADMIN, db: Session = DATABASE):
    return public_item(find(db, actor, item_id), db)


def save(payload, actor, db, item=None):
    from sqlalchemy.exc import IntegrityError
    if payload.version != (item.version if item else 0):
        raise HTTPException(409, "邮箱配置已更新，请刷新后重试")
    code = payload.authorization_code.get_secret_value().strip() if payload.authorization_code else ""
    changed_credentials = not item or item.email != payload.email or item.provider != payload.provider
    if (changed_credentials and not code) or (code and not 8 <= len(code) <= 256):
        raise HTTPException(422, "请填写有效的独立邮箱授权码")
    senders = payload.senders if payload.senders is not None else sender_rules(item.senders_json) if item else BANKS[payload.bank]["senders"]
    enabled = payload.polling_enabled if payload.polling_enabled is not None else item.enabled if item else False
    if enabled and not senders:
        raise HTTPException(422, "senders_required")
    values = {"deleted_at": None, "recent_only": payload.recent_only, "email": payload.email, "provider": payload.provider, "bank": payload.bank,
        "cron": payload.cron, "senders_json": json.dumps(senders), "enabled": enabled,
        "next_run_at": next_run(payload.cron, db.get(Organization, actor.organization_id).timezone) if enabled else None,
        "requested": False, "lease_token": None, "lease_until": None}
    if code:
        values["encrypted_code"] = cipher().encrypt(code.encode()).decode()
    if changed_credentials or code:
        values.update(verified_at=None, verification_result="unverified")
    try:
        if item:
            changed = db.execute(update(AutomaticItem).where(AutomaticItem.id == item.id,
                AutomaticItem.version == payload.version).values(**values, version=payload.version + 1))
            if changed.rowcount != 1:
                raise HTTPException(409, "邮箱配置已更新，请刷新后重试")
        else:
            item = AutomaticItem(organization_id=actor.organization_id, **values)
            db.add(item)
        db.flush()
        record(db, actor.organization_id, actor.user_id, item.id, "automatic.configure")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "automatic_item_exists") from None
    return public_item(item, db)


@router.post("", status_code=201)
def create_item(payload: AutomaticInput, actor: Membership = ADMIN, db: Session = DATABASE):
    previous = db.scalar(select(AutomaticItem).where(AutomaticItem.organization_id == actor.organization_id,
        AutomaticItem.email == payload.email, AutomaticItem.provider == payload.provider, AutomaticItem.bank == payload.bank,
        AutomaticItem.deleted_at.is_not(None)))
    if previous:
        if payload.version != 0 or not payload.authorization_code:
            raise HTTPException(422, "请填写有效的独立邮箱授权码")
        return save(payload.model_copy(update={"version": previous.version}), actor, db, previous)
    return save(payload, actor, db)


@router.put("/{item_id}")
def update_item(item_id: str, payload: AutomaticInput, actor: Membership = ADMIN, db: Session = DATABASE):
    return save(payload, actor, db, find(db, actor, item_id))


@router.delete("/{item_id}", status_code=204)
def delete_item(item_id: str, version: int, actor: Membership = ADMIN, db: Session = DATABASE):
    item = find(db, actor, item_id)
    changed = db.execute(update(AutomaticItem).where(AutomaticItem.id == item_id,
        AutomaticItem.version == version, AutomaticItem.deleted_at.is_(None)).values(
        deleted_at=utc_now(), enabled=False, requested=False, next_run_at=None,
        lease_until=None, lease_token=None, encrypted_code="", version=version + 1))
    if changed.rowcount != 1:
        raise HTTPException(409, "邮箱配置已更新，请刷新后重试")
    record(db, actor.organization_id, actor.user_id, item_id, "automatic.delete")
    db.commit()


def verify(payload, actor, db, item=None):
    if payload.version != (item.version if item else 0):
        raise HTTPException(409, "邮箱配置已更新，请刷新后重试")
    supplied = payload.authorization_code.get_secret_value().strip() if payload.authorization_code else ""
    stored = None
    if item and item.email == payload.email and item.provider == payload.provider:
        with suppress(InvalidToken, ValueError):
            stored = cipher().decrypt(item.encrypted_code.encode()).decode()
    code = supplied or stored
    if not code or not 8 <= len(code) <= 256:
        raise HTTPException(422, "请填写有效的独立邮箱授权码")
    item_id = item.id if item else None
    db.rollback()
    client = None
    try:
        client = MAIL_PROVIDERS[payload.provider]["open"](payload.email, code)
        outcome = "connected"
    except (OSError, imaplib.IMAP4.error, InvalidToken, ValueError) as error:
        outcome = failure_code(error)
    finally:
        if client:
            with suppress(Exception):
                client.logout()
    if item_id and code == stored:
        db.execute(update(AutomaticItem).where(AutomaticItem.id == item_id,
            AutomaticItem.version == payload.version).values(verification_result=outcome,
            verified_at=utc_now() if outcome == "connected" else None))
        db.commit()
    return {"ok": outcome == "connected", "result": outcome}


@router.post("/test")
def test_new(payload: AutomaticInput, actor: Membership = ADMIN, db: Session = DATABASE):
    return verify(payload, actor, db)


@router.post("/{item_id}/test")
def test_saved(item_id: str, payload: AutomaticInput, actor: Membership = ADMIN, db: Session = DATABASE):
    return verify(payload, actor, db, find(db, actor, item_id))


@router.post("/{item_id}/pull", status_code=202)
def request_pull(item_id: str, payload: dict, background_tasks: BackgroundTasks,
                 actor: Membership = ADMIN, db: Session = DATABASE):
    item = find(db, actor, item_id)
    if payload.get("version") != item.version:
        raise HTTPException(409, "邮箱配置已更新，请刷新后重试")
    if not sender_rules(item.senders_json):
        raise HTTPException(422, "senders_required")
    changed = db.execute(update(AutomaticItem).where(AutomaticItem.id == item_id,
        AutomaticItem.version == item.version, AutomaticItem.requested.is_(False),
        or_(AutomaticItem.lease_until.is_(None), AutomaticItem.lease_until <= utc_now())
    ).values(requested=True))
    if changed.rowcount != 1:
        raise HTTPException(409, "pull_busy")
    record(db, actor.organization_id, actor.user_id, item.id, "automatic.pull")
    db.commit()
    background_tasks.add_task(poll_item, item_id)
    return public_item(item, db)


def retrieval_since(now, timezone):
    today = now.astimezone(ZoneInfo(timezone)).date()
    return date(today.year - 1, today.month, min(today.day, calendar.monthrange(today.year - 1, today.month)[1]))


def poll_item(item_id, factory=SessionLocal):
    token, now = new_id(), utc_now()
    with factory() as db:
        claimed = db.execute(update(AutomaticItem).where(AutomaticItem.id == item_id, AutomaticItem.deleted_at.is_(None),
            or_(AutomaticItem.requested.is_(True), AutomaticItem.enabled.is_(True) & (AutomaticItem.next_run_at <= now)),
            or_(AutomaticItem.lease_until.is_(None), AutomaticItem.lease_until <= now)
        ).values(lease_until=now + timedelta(minutes=30), lease_token=token))
        if claimed.rowcount != 1:
            db.rollback()
            return
        db.commit()
        item = db.get(AutomaticItem, item_id)
        org, version, email, provider, bank, encrypted = item.organization_id, item.version, item.email, item.provider, item.bank, item.encrypted_code
        since = retrieval_since(now, db.get(Organization, org).timezone) if item.recent_only else None
        senders = [value["address"] for value in sender_rules(item.senders_json)]
        known = db.execute(select(MailboxMessage.uid_validity, MailboxMessage.uid).where(
            MailboxMessage.organization_id == org, MailboxMessage.mailbox_email == email)).all()
    client, result, imported = None, "success", 0
    try:
        client = MAIL_PROVIDERS[provider]["open"](email, cipher().decrypt(encrypted.encode()).decode())
        validity, messages = read_messages(client, senders, since, known)
        with factory() as db:
            protected = db.execute(update(AutomaticItem).where(AutomaticItem.id == item_id,
                AutomaticItem.version == version, AutomaticItem.lease_token == token).values(version=version))
            if protected.rowcount != 1:
                db.rollback()
                return
            # Different automatic items can read the same inbox. Serialize deduplication by organization.
            db.execute(update(Organization).where(Organization.id == org).values(name=Organization.name))
            for uid, source, state in messages:
                exists = db.scalar(select(MailboxMessage.id).where(MailboxMessage.organization_id == org,
                    MailboxMessage.mailbox_email == email, MailboxMessage.uid_validity == validity, MailboxMessage.uid == uid))
                if exists:
                    continue
                message = MailboxMessage(organization_id=org, mailbox_email=email, uid_validity=validity,
                    uid=uid, encrypted_source=source, status=state)
                db.add(message)
                db.flush()
                db.add(AutomaticMailSource(message_id=message.id, item_id=item_id, bank=bank))
                imported += state == "pending_parse"
            db.commit()
        from app.consumption.mail_parsing import parse_pending
        parse_pending(org, factory)
    except Exception as error:  # noqa: BLE001 - isolate worker failures without logging credentials or messages
        result = failure_code(error) if isinstance(error, (OSError, imaplib.IMAP4.error, InvalidToken, ValueError)) else "sync_failed"
        imported = 0
    finally:
        if client:
            with suppress(Exception):
                client.logout()
        with factory() as db:
            item = db.get(AutomaticItem, item_id)
            if item and item.lease_token == token:
                db.execute(update(AutomaticItem).where(AutomaticItem.id == item_id, AutomaticItem.lease_token == token)
                    .values(last_run_at=utc_now(), last_result=result, last_imported=imported, requested=False,
                        lease_token=None, lease_until=None, next_run_at=next_run(item.cron,
                            db.get(Organization, org).timezone) if item.enabled else None))
                db.commit()


def run_due(factory=SessionLocal):
    with factory() as db:
        ids = list(db.scalars(select(AutomaticItem.id).where(AutomaticItem.deleted_at.is_(None), or_(AutomaticItem.requested.is_(True),
            AutomaticItem.enabled.is_(True) & (AutomaticItem.next_run_at <= utc_now())))))
    for item_id in ids:
        poll_item(item_id, factory)


def migrate_legacy(db):
    for connection in db.scalars(select(MailboxConnection)):
        if db.get(LegacyAutomaticMigration, connection.organization_id):
            continue
        polling = db.get(MailboxPolling, connection.organization_id)
        schedule = db.get(MailboxSchedule, connection.organization_id)
        item = AutomaticItem(organization_id=connection.organization_id, provider="qq", bank="cmb",
            email=connection.email, encrypted_code=connection.encrypted_code, version=connection.version,
            enabled=bool(polling and polling.enabled), cron=schedule.cron if schedule else DEFAULT_CRON,
            senders_json=polling.senders_json if polling and sender_rules(polling.senders_json) else json.dumps(BANKS["cmb"]["senders"]),
            verification_result=polling.verification_result if polling else "unverified",
            verified_at=polling.verified_at if polling else None, last_run_at=polling.last_run_at if polling else None,
            last_result=polling.last_result if polling else "never", last_imported=polling.last_imported if polling else 0,
            next_run_at=polling.next_run_at if polling and polling.enabled else None,
            requested=bool(schedule and schedule.requested))
        db.add(item)
        db.flush()
        db.add(LegacyAutomaticMigration(organization_id=connection.organization_id, item_id=item.id))
        if polling:
            polling.enabled, polling.next_run_at = False, None
        if schedule:
            schedule.requested = False
    db.commit()
