"""Read-only IMAP polling. Imported messages await a bank parser; they are not expenses."""
import asyncio
from contextlib import suppress
from datetime import date, datetime, timedelta, UTC
from zoneinfo import ZoneInfo
from croniter import croniter
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
import imaplib
import json
import logging
import re
import ssl

from cryptography.fernet import InvalidToken
from sqlalchemy import Date, DateTime, ForeignKey, String, Text, UniqueConstraint, or_, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import SessionLocal, Base, new_id, utc_now
from app.identity.models import Organization


class MailboxPolling(Base):
    __tablename__ = "mailbox_polling"
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=False)
    interval_minutes: Mapped[int] = mapped_column(default=30)
    senders_json: Mapped[str] = mapped_column(Text, default="[]")
    since: Mapped[date] = mapped_column(Date)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_result: Mapped[str] = mapped_column(String(40), default="never")
    last_imported: Mapped[int] = mapped_column(default=0)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_result: Mapped[str] = mapped_column(String(40), default="unverified")
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[str | None] = mapped_column(String(36))


DEFAULT_CRON = "0 0 1 * *"


class MailboxSchedule(Base):
    __tablename__ = "mailbox_schedules"
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    cron: Mapped[str] = mapped_column(String(120), default=DEFAULT_CRON)
    requested: Mapped[bool] = mapped_column(default=False)


def next_run(expression: str, timezone: str, now=None):
    return croniter(expression, (now or utc_now()).astimezone(ZoneInfo(timezone)),
                    max_years_between_matches=8).get_next(datetime).astimezone(UTC)


def sender_rules(raw):
    return [{"address": item, "note": ""} if isinstance(item, str) else item for item in json.loads(raw)]


class MailboxMessage(Base):
    __tablename__ = "mailbox_messages"
    __table_args__ = (UniqueConstraint("organization_id", "mailbox_email", "uid_validity", "uid"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    mailbox_email: Mapped[str] = mapped_column(String(254))
    uid_validity: Mapped[str] = mapped_column(String(80))
    uid: Mapped[str] = mapped_column(String(40))
    encrypted_source: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="pending_parse")


def open_mailbox(email: str, code: str):
    client = imaplib.IMAP4_SSL("imap.qq.com", 993, ssl_context=ssl.create_default_context(), timeout=15)
    try:
        client.login(email, code)
        status, _ = client.select("INBOX", readonly=True)
        if status != "OK":
            raise imaplib.IMAP4.error("Cannot open inbox")
        return client
    except BaseException:
        with suppress(Exception):
            client.logout()
        raise


def failure_code(error: Exception) -> str:
    if isinstance(error, InvalidToken):
        return "decryption_failed"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, imaplib.IMAP4.error):
        return "authentication_failed"
    return "connection_failed"


def test_connection(email: str, code: str) -> str:
    try:
        client = open_mailbox(email, code)
        with suppress(Exception):
            client.logout()
        return "connected"
    except (OSError, imaplib.IMAP4.error) as error:
        # Do not return server responses: they may contain private account details.
        return failure_code(error)


def read_messages(client, senders, since, known_rows):
    _, validity_data = client.response("UIDVALIDITY")
    if not validity_data or not validity_data[0]:
        raise imaplib.IMAP4.error("Missing UID validity")
    validity = validity_data[0].decode()
    known = {uid for namespace, uid in known_rows if namespace == validity}
    from app.consumption.mailbox import cipher
    since_text = None
    if since:
        month = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")[since.month - 1]
        since_text = f"{since.day:02d}-{month}-{since.year}"
    candidates = set()
    for sender in senders:
        status, found = client.uid("search", None, *( ("SINCE", since_text) if since_text else () ), "FROM", sender)
        if status != "OK":
            raise imaplib.IMAP4.error("Search failed")
        candidates.update(uid.decode() for uid in (found[0] or b"").split())
    messages = []
    for uid in sorted(candidates - known, key=int)[:20]:
        status, size_data = client.uid("fetch", uid, "(RFC822.SIZE)")
        size_text = b" ".join(part for part in size_data if isinstance(part, bytes))
        size = re.search(rb"RFC822.SIZE\s+(\d+)", size_text)
        if status != "OK" or not size:
            raise imaplib.IMAP4.error("Size lookup failed")
        if int(size[1]) > 5 * 1024 * 1024:
            messages.append((uid, "", "oversize"))
            continue
        status, parts = client.uid("fetch", uid, "(BODY.PEEK[])")
        if status != "OK":
            raise imaplib.IMAP4.error("Message fetch failed")
        raw = next((part[1] for part in parts if isinstance(part, tuple)), b"")
        if not raw or len(raw) > 5 * 1024 * 1024:
            continue
        message = BytesParser(policy=policy.default).parsebytes(raw)
        # IMAP FROM is a substring search. Enforce exact addresses locally.
        if parseaddr(str(message.get("From", "")))[1].lower() not in senders:
            messages.append((uid, "", "filtered"))
            continue
        messages.append((uid, cipher().encrypt(raw).decode(), "pending_parse"))
    return validity, messages


def poll_one(organization_id: str, factory=SessionLocal) -> None:
    from app.consumption.mailbox import MailboxConnection, cipher

    now = utc_now()
    token = new_id()
    with factory() as db:
        claimed = db.execute(update(MailboxPolling).where(
            MailboxPolling.organization_id == organization_id,
            or_(MailboxPolling.organization_id.in_(select(MailboxSchedule.organization_id).where(MailboxSchedule.requested.is_(True))),
                (MailboxPolling.enabled.is_(True) & (MailboxPolling.next_run_at <= now))),
            or_(MailboxPolling.lease_until.is_(None), MailboxPolling.lease_until <= now),
        ).values(lease_until=now + timedelta(minutes=30), lease_token=token))
        if claimed.rowcount != 1:
            db.rollback()
            return
        db.commit()
        options = db.get(MailboxPolling, organization_id)
        connection = db.get(MailboxConnection, organization_id)
        if not connection:
            return
        version, email, encrypted = connection.version, connection.email, connection.encrypted_code
        senders = [item["address"] for item in sender_rules(options.senders_json)]
        since = options.since
        known_rows = db.execute(select(MailboxMessage.uid_validity, MailboxMessage.uid).where(
            MailboxMessage.organization_id == organization_id, MailboxMessage.mailbox_email == email,
        )).all()
    client = None
    result, imported = "success", 0
    try:
        code = cipher().decrypt(encrypted.encode()).decode()
        client = open_mailbox(email, code)
        validity, messages = read_messages(client, senders, since, known_rows)
        with factory() as db:
            # Serialize the short write with configuration changes, never with network I/O.
            locked = db.execute(update(MailboxConnection).where(
                MailboxConnection.organization_id == organization_id,
                MailboxConnection.version == version,
            ).values(version=version))
            if locked.rowcount != 1:
                db.rollback()
                return
            for uid, source, state in messages:
                db.add(MailboxMessage(organization_id=organization_id, mailbox_email=email,
                    uid_validity=validity, uid=uid, encrypted_source=source, status=state))
                imported += state == "pending_parse"
            db.commit()
        from app.consumption.mail_parsing import parse_pending
        parse_pending(organization_id, factory)
    except Exception as error:
        result = failure_code(error) if isinstance(error, (OSError, imaplib.IMAP4.error, InvalidToken, ValueError)) else "sync_failed"
        imported = 0
    finally:
        if client:
            with suppress(Exception):
                client.logout()
        with factory() as db:
            row = db.get(MailboxPolling, organization_id)
            if row and row.lease_token == token:
                schedule = db.get(MailboxSchedule, organization_id)
                completed = db.execute(update(MailboxPolling).where(
                    MailboxPolling.organization_id == organization_id,
                    MailboxPolling.lease_token == token,
                ).values(last_run_at=utc_now(), last_result=result, last_imported=imported,
                    next_run_at=next_run(
                        (schedule.cron if schedule else DEFAULT_CRON),
                        db.get(Organization, organization_id).timezone,
                    ) if row.enabled else None,
                    lease_until=None, lease_token=None))
                if completed.rowcount == 1 and schedule:
                    schedule.requested = False
                db.commit()


async def scheduler() -> None:
    while True:
        try:
            with SessionLocal() as db:
                due = list(db.scalars(select(MailboxPolling.organization_id).where(
                    or_(MailboxPolling.organization_id.in_(select(MailboxSchedule.organization_id).where(MailboxSchedule.requested.is_(True))),
                        MailboxPolling.enabled.is_(True) & (MailboxPolling.next_run_at <= utc_now())),
                )))
            for organization_id in due:
                await asyncio.to_thread(poll_one, organization_id)
            from app.consumption.automatic import run_due
            await asyncio.to_thread(run_due)
            from app.consumption.mail_parsing import parse_pending
            await asyncio.to_thread(parse_pending)
        except Exception:
            logging.getLogger(__name__).warning("Mailbox polling cycle failed; retrying in 30 seconds.")
        await asyncio.sleep(30)
