"""Cached mail -> versioned statement rows -> explicitly confirmed consumption."""
import hashlib
import json
from datetime import date, datetime
from decimal import Decimal

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.consumption.mailbox_jobs import MailboxMessage
from app.consumption.models import Consumption
from app.consumption.parsers import parse_message
from app.consumption.schemas import ConsumptionRead
from app.core.audit import record
from app.core.database import Base, SessionLocal, get_db, new_id, utc_now
from app.identity.access import administrator
from app.identity.models import Membership, Organization


class BankAccount(Base):
    __tablename__ = "bank_accounts"
    __table_args__ = (UniqueConstraint("organization_id", "bank", "card_tail", "currency"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    bank: Mapped[str] = mapped_column(String(30), default="cmb")
    name: Mapped[str] = mapped_column(String(120))
    card_tail: Mapped[str] = mapped_column(String(4))
    currency: Mapped[str] = mapped_column(String(3))
    enabled: Mapped[bool] = mapped_column(default=True)


class MailStatement(Base):
    __tablename__ = "mail_statements"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    message_id: Mapped[str] = mapped_column(ForeignKey("mailbox_messages.id"), unique=True)
    parser: Mapped[str] = mapped_column(String(60))
    parser_version: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(String(60))
    content_hash: Mapped[str] = mapped_column(String(64))
    parsed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class StatementTransaction(Base):
    __tablename__ = "statement_transactions"
    __table_args__ = (UniqueConstraint("statement_id", "position"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    statement_id: Mapped[str] = mapped_column(ForeignKey("mail_statements.id"), index=True)
    position: Mapped[int]
    candidate_json: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    version: Mapped[int] = mapped_column(default=1)
    account_id: Mapped[str | None] = mapped_column(ForeignKey("bank_accounts.id"))
    consumption_id: Mapped[str | None] = mapped_column(ForeignKey("consumptions.id"), unique=True)


def fingerprint(candidate):
    fields = {key: candidate.get(key) for key in ("card_tail", "occurred_on", "amount", "currency", "kind", "merchant")}
    if fields["amount"]:
        fields["amount"] = str(Decimal(fields["amount"]).normalize())
    return hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def parse_cached(message_id: str, factory=SessionLocal):
    from app.consumption.mailbox import cipher
    with factory() as db:
        # Hold the short database transaction throughout local parsing. No network requests.
        claimed = db.execute(update(MailboxMessage).where(
            MailboxMessage.id == message_id,
            MailboxMessage.status.in_(("pending_parse", "parse_queued")),
        ).values(status="parsing"))
        if claimed.rowcount != 1:
            db.rollback()
            return
        message = db.get(MailboxMessage, message_id)
        if db.scalar(select(MailStatement.id).where(MailStatement.message_id == message_id)):
            message.status = "needs_review"
            db.commit()
            return
        raw = None
        try:
            raw = cipher().decrypt(message.encrypted_source.encode())
            result = parse_message(raw)
        except InvalidToken:
            from app.consumption.parsers import ParseResult
            result = ParseResult(reason="decryption_failed")
        except Exception:  # noqa: BLE001 - isolate untrusted parser input; expose no private exception text
            # Diagnostics never include decoder/parser exceptions or private message content.
            from app.consumption.parsers import ParseResult
            result = ParseResult(reason="malformed_message")
        statement = MailStatement(organization_id=message.organization_id, message_id=message.id,
            parser=result.parser, parser_version=result.version, reason=result.reason,
            content_hash=hashlib.sha256(raw if raw is not None else message.encrypted_source.encode()).hexdigest())
        db.add(statement)
        db.flush()
        for index, candidate in enumerate(result.transactions):
            key = fingerprint(candidate)
            duplicate = db.scalar(select(StatementTransaction.id).where(
                StatementTransaction.organization_id == message.organization_id,
                StatementTransaction.fingerprint == key,
                StatementTransaction.statement_id != statement.id,
            ))
            if duplicate:
                candidate["issues"].append("possible_duplicate")
            account = None
            if candidate.get("card_tail") and candidate.get("currency"):
                account = db.scalar(select(BankAccount).where(
                    BankAccount.organization_id == message.organization_id,
                    BankAccount.bank == "cmb", BankAccount.card_tail == candidate["card_tail"],
                    BankAccount.currency == candidate["currency"], BankAccount.enabled.is_(True),
                ))
            if not account and "account_required" not in candidate["issues"]:
                candidate["issues"].append("account_required")
            db.add(StatementTransaction(organization_id=message.organization_id,
                statement_id=statement.id, position=index, candidate_json=json.dumps(candidate, ensure_ascii=False),
                fingerprint=key, account_id=account.id if account else None,
                status="non_consumption" if candidate.get("kind") == "repayment" else "pending"))
        message.status = "needs_review" if result.transactions else "unsupported"
        db.commit()


def parse_pending(organization_id: str | None = None, factory=SessionLocal):
    with factory() as db:
        query = select(MailboxMessage.id).where(MailboxMessage.status.in_(("pending_parse", "parse_queued")))
        if organization_id:
            query = query.where(MailboxMessage.organization_id == organization_id)
        ids = list(db.scalars(query.order_by(MailboxMessage.id).limit(50)))
    for message_id in ids:
        parse_cached(message_id, factory)


ADMINISTRATOR = Depends(administrator)
DATABASE = Depends(get_db)

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/mailbox", tags=["mail-parsing"])


@router.post("/parse", status_code=202)
def enqueue_parse(background_tasks: BackgroundTasks, actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    queued = db.execute(update(MailboxMessage).where(
        MailboxMessage.organization_id == actor.organization_id,
        MailboxMessage.status == "pending_parse",
    ).values(status="parse_queued"))
    record(db, actor.organization_id, actor.user_id, actor.organization_id, "mailbox.parse")
    db.commit()
    background_tasks.add_task(parse_pending, actor.organization_id)
    return {"queued": queued.rowcount}


def transaction_view(row):
    return {"id": row.id, "statement_id": row.statement_id, "version": row.version,
            "status": row.status, "account_id": row.account_id, "consumption_id": row.consumption_id,
            "candidate": json.loads(row.candidate_json)}


@router.get("/statements")
def list_statements(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                    actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    statements = list(db.scalars(select(MailStatement).where(MailStatement.organization_id == actor.organization_id)
                                  .order_by(MailStatement.parsed_at.desc(), MailStatement.id).offset(offset).limit(limit)))
    details = {}
    for transaction in db.scalars(select(StatementTransaction).where(
        StatementTransaction.organization_id == actor.organization_id,
        StatementTransaction.statement_id.in_([row.id for row in statements]),
    )):
        info = details.setdefault(transaction.statement_id, {"total": 0, "pending": 0, "confirmed": 0,
            "ignored": 0, "non_consumption": 0, "dates": [], "tails": set()})
        info["total"] += 1
        info[transaction.status] += 1
        candidate = json.loads(transaction.candidate_json)
        if candidate.get("occurred_on"):
            info["dates"].append(candidate["occurred_on"])
        if candidate.get("card_tail"):
            info["tails"].add(candidate["card_tail"])
    result = []
    for row in statements:
        info = details.get(row.id, {"total": 0, "pending": 0, "confirmed": 0, "ignored": 0,
                                   "non_consumption": 0, "dates": [], "tails": set()})
        dates, tails = info.pop("dates"), info.pop("tails")
        result.append({"id": row.id, "message_id": row.message_id, "parser": row.parser,
            "parser_version": row.parser_version, "reason": row.reason, "parsed_at": row.parsed_at,
            **info, "start_date": min(dates) if dates else None, "end_date": max(dates) if dates else None,
            "card_tails": sorted(tails)})
    return result


@router.get("/review-summary")
def review_summary(actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    counts = dict(db.execute(select(StatementTransaction.status, func.count()).where(
        StatementTransaction.organization_id == actor.organization_id,
    ).group_by(StatementTransaction.status)).all())
    messages = dict(db.execute(select(MailboxMessage.status, func.count()).where(
        MailboxMessage.organization_id == actor.organization_id,
    ).group_by(MailboxMessage.status)).all())
    return {"pending": counts.get("pending", 0), "confirmed": counts.get("confirmed", 0),
        "non_consumption": counts.get("non_consumption", 0), "ignored": counts.get("ignored", 0),
        "unsupported": messages.get("unsupported", 0),
        "processing": sum(messages.get(state, 0) for state in ("pending_parse", "parse_queued", "parsing"))}


@router.get("/messages")
def list_messages(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                  actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    rows = db.execute(select(MailboxMessage, MailStatement).outerjoin(
        MailStatement, MailStatement.message_id == MailboxMessage.id,
    ).where(MailboxMessage.organization_id == actor.organization_id)
        .order_by(MailboxMessage.id).offset(offset).limit(limit)).all()
    return [{"id": message.id, "status": message.status,
             "statement_id": statement.id if statement else None,
             "reason": statement.reason if statement else None} for message, statement in rows]


@router.get("/statements/{statement_id}/transactions")
def list_transactions(statement_id: str, offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
                      status: str | None = Query(None, pattern=r"^(pending|confirmed|ignored|non_consumption)$"),
                      actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    statement = db.get(MailStatement, statement_id)
    if not statement or statement.organization_id != actor.organization_id:
        raise HTTPException(404, "statement_not_found")
    query = select(StatementTransaction).where(
        StatementTransaction.statement_id == statement_id,
    )
    if status:
        query = query.where(StatementTransaction.status == status)
    return [transaction_view(row) for row in db.scalars(query.order_by(StatementTransaction.position).offset(offset).limit(limit))]


class AccountInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    card_tail: str = Field(pattern=r"^\d{4}$")
    currency: str = Field(default="CNY", pattern=r"^[A-Z]{3}$")


@router.get("/accounts")
def list_accounts(actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    return [{"id": row.id, "bank": row.bank, "name": row.name, "card_tail": row.card_tail,
             "currency": row.currency, "enabled": row.enabled}
            for row in db.scalars(select(BankAccount).where(BankAccount.organization_id == actor.organization_id))]


@router.post("/accounts", status_code=201)
def create_account(payload: AccountInput, actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    from sqlalchemy.exc import IntegrityError
    row = BankAccount(organization_id=actor.organization_id, **payload.model_dump())
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "account_exists") from None
    record(db, actor.organization_id, actor.user_id, row.id, "mailbox.account.create")
    db.commit()
    return {"id": row.id}


class ReviewInput(BaseModel):
    version: int = Field(ge=1)
    action: str = Field(pattern=r"^(confirm|ignore)$")
    account_id: str | None = None
    occurred_on: date | None = None
    accounting_on: date | None = None
    amount: Decimal | None = Field(default=None, gt=0, max_digits=19, decimal_places=4)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    kind: str | None = Field(default=None, pattern=r"^(expense|refund)$")
    merchant: str | None = Field(default=None, max_length=160)
    accept_duplicate: bool = False


@router.post("/transactions/{transaction_id}/review")
def review_transaction(transaction_id: str, payload: ReviewInput,
                       actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    try:
        return apply_review(transaction_id, payload, actor, db)
    except Exception:
        db.rollback()
        raise


def apply_review(transaction_id, payload, actor, db):
    # Serialize duplicate checks for concurrent reviews in the same organization.
    db.execute(update(Organization).where(Organization.id == actor.organization_id).values(name=Organization.name))
    locked = db.execute(update(StatementTransaction).where(
        StatementTransaction.id == transaction_id,
        StatementTransaction.organization_id == actor.organization_id,
        StatementTransaction.version == payload.version, StatementTransaction.status == "pending",
    ).values(version=StatementTransaction.version + 1))
    if locked.rowcount != 1:
        raise HTTPException(409, "transaction_already_reviewed")
    row = db.get(StatementTransaction, transaction_id)
    candidate = json.loads(row.candidate_json)
    if payload.action == "ignore":
        row.status = "ignored"
    else:
        values = {**candidate, **payload.model_dump(exclude_none=True, exclude={"version", "action", "accept_duplicate", "account_id"})}
        account = db.get(BankAccount, payload.account_id or row.account_id or "")
        if not account or account.organization_id != actor.organization_id or not account.enabled:
            raise HTTPException(422, "account_required")
        if not all(values.get(key) for key in ("occurred_on", "amount", "currency")) or values.get("kind") not in ("expense", "refund"):
            raise HTTPException(422, "transaction_fields_required")
        if values["currency"] != account.currency:
            raise HTTPException(422, "account_currency_mismatch")
        occurred = date.fromisoformat(values["occurred_on"]) if isinstance(values["occurred_on"], str) else values["occurred_on"]
        accounting = payload.accounting_on or occurred
        if values["kind"] == "refund" and not payload.accounting_on:
            raise HTTPException(422, "refund_accounting_required")
        if values["kind"] != "refund" and accounting != occurred:
            raise HTTPException(422, "invalid_accounting_date")
        amount = Decimal(values["amount"])
        duplicate = db.scalar(select(Consumption.id).where(
            Consumption.organization_id == actor.organization_id, Consumption.occurred_on == occurred,
            Consumption.amount == amount, Consumption.currency == values["currency"],
            Consumption.kind == values["kind"], Consumption.merchant == values.get("merchant", ""),
        ))
        if (duplicate or "possible_duplicate" in candidate.get("issues", [])) and not payload.accept_duplicate:
            raise HTTPException(409, "possible_duplicate")
        item = Consumption(organization_id=actor.organization_id, created_by=actor.user_id,
            occurred_on=occurred, accounting_on=accounting, amount=amount, currency=values["currency"],
            kind=values["kind"], merchant=values.get("merchant", ""), source="mail", status="confirmed")
        db.add(item)
        db.flush()
        row.account_id, row.consumption_id, row.status = account.id, item.id, "confirmed"
        record(db, actor.organization_id, actor.user_id, item.id, "consumption.mail.confirm",
               after=ConsumptionRead.model_validate(item).model_dump_json())
    record(db, actor.organization_id, actor.user_id, row.id, "mailbox.transaction." + payload.action)
    db.flush()
    remaining = db.scalar(select(StatementTransaction.id).where(
        StatementTransaction.statement_id == row.statement_id, StatementTransaction.status == "pending",
    ).limit(1))
    if not remaining:
        statement = db.get(MailStatement, row.statement_id)
        statement.reason = "review_completed"
        db.get(MailboxMessage, statement.message_id).status = "parsed"
    db.commit()
    return transaction_view(row)
