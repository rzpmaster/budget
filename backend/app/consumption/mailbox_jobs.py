"""Read-only IMAP polling. Imported messages await a bank parser; they are not expenses."""
import asyncio
import imaplib
import json
import logging
import re
import socket
import ssl
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from time import monotonic
from zoneinfo import ZoneInfo

from croniter import croniter
from cryptography.fernet import InvalidToken
from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    or_,
    select,
    update,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, SessionLocal, new_id, utc_now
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


QQ_HOST = "imap.qq.com"
QQ_PORT = 993


class _QQClient(imaplib.IMAP4_SSL):
    """Connect to one DNS result while verifying the original IMAP hostname."""

    def __init__(self, address, context, timeout):
        self.address = address
        super().__init__(QQ_HOST, QQ_PORT, ssl_context=context, timeout=timeout)

    def _create_socket(self, timeout):
        raw = socket.create_connection((self.address, self.port), timeout=timeout)
        try:
            return self.ssl_context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def _open_address(address, context, timeout, email, code):
    client = _QQClient(address, context, timeout)
    try:
        client.login(email, code)
        status, _ = client.select("INBOX", readonly=True)
        if status != "OK":
            raise imaplib.IMAP4.error("Cannot open inbox")
        client.sock.settimeout(30)  # Statement downloads can be slower than handshakes.
        return client
    except BaseException:
        with suppress(Exception):
            client.shutdown()
        raise


def open_mailbox(email: str, code: str):
    results = socket.getaddrinfo(QQ_HOST, QQ_PORT, type=socket.SOCK_STREAM,
                                 flags=socket.AI_ADDRCONFIG)
    addresses = list(dict.fromkeys(result[4][0] for result in results))
    if not addresses:
        raise OSError("No IMAP addresses")
    context = ssl.create_default_context()
    deadline = monotonic() + 24
    # imaplib normally stops at the first TCP connection, even if TLS then stalls.
    for attempt in range(3):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("IMAP connection timed out")
        try:
            return _open_address(addresses[attempt % len(addresses)], context,
                                 min(8, remaining), email, code)
        except ssl.SSLCertVerificationError:
            raise
        except (OSError, imaplib.IMAP4.abort) as error:
            if attempt == 2:
                raise
            logging.getLogger(__name__).warning("Retrying IMAP connection (%s)", type(error).__name__)


def failure_code(error: Exception) -> str:
    if isinstance(error, InvalidToken):
        return "decryption_failed"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, imaplib.IMAP4.abort):
        return "connection_failed"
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


def fetch_messages(connect, email, code, senders, since, known_rows):
    # Only repeat read-only work. The caller commits one complete batch.
    for attempt in range(2):
        client = connect(email, code)
        try:
            batch = read_messages(client, senders, since, known_rows)
        except (TimeoutError, ConnectionError, ssl.SSLEOFError, imaplib.IMAP4.abort):
            with suppress(Exception):
                client.shutdown()
            if attempt:
                raise
            logging.getLogger(__name__).warning("Reconnecting after interrupted IMAP read")
        except BaseException:
            with suppress(Exception):
                client.shutdown()
            raise
        else:
            with suppress(Exception):
                client.logout()
            return batch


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
    result, imported = "success", 0
    try:
        code = cipher().decrypt(encrypted.encode()).decode()
        validity, messages = fetch_messages(open_mailbox, email, code, senders, since, known_rows)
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
    except Exception as error:  # noqa: BLE001 - isolate polling failures without exposing mailbox data
        result = failure_code(error) if isinstance(error, (OSError, imaplib.IMAP4.error, InvalidToken, ValueError)) else "sync_failed"
        imported = 0
    finally:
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
        except Exception:  # noqa: BLE001 - keep the scheduler running after a failed cycle
            logging.getLogger(__name__).warning("Mailbox polling cycle failed; retrying in 30 seconds.")
        await asyncio.sleep(30)
