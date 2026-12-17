"""Cached mail -> versioned statement rows -> explicitly confirmed consumption."""
import hashlib
import json
from datetime import date, datetime, time
from decimal import Decimal

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.consumption.mailbox_jobs import MailboxMessage
from app.consumption.models import Consumption
from app.consumption.parsers import parse_message
from app.consumption.refunds import RefundLink, refunded
from app.consumption.schemas import ConsumptionRead
from app.core.audit import record
from app.core.database import Base, SessionLocal, get_db, new_id, utc_now
from app.identity.access import administrator
from app.identity.models import Membership, Organization


class MailDeletion(Base):
    __tablename__ = "mail_deletions"
    message_id: Mapped[str] = mapped_column(ForeignKey("mailbox_messages.id"), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    deleted_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    previous_status: Mapped[str] = mapped_column(String(30))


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


def same_statement(left, right):
    """Require complete row multiplicity and merchant agreement across PDF/HTML."""
    if not left or len(left) != len(right):
        return False
    remaining = list(right)
    for row in sorted(left, key=lambda value: -len(value.get("merchant") or "")):
        if row.get("issues") and any(issue in row["issues"] for issue in ("malformed_row", "ambiguous_date", "invalid_amount", "unknown_currency")):
            return False
        def matches(other):
            keys = ("currency", "card_tail", "kind") if row.get("kind") == "repayment" else ("occurred_on", "currency", "card_tail", "kind")
            if any(not row.get(k) or row.get(k) != other.get(k) for k in keys):
                return False
            if not row.get("amount") or not other.get("amount") or Decimal(row["amount"]) != Decimal(other["amount"]):
                return False
            a, b = ("".join((value.get("merchant") or "").split()) for value in (row, other))
            return bool(a and b and (a == b or min(len(a), len(b)) >= 12 and (a.startswith(b) or b.startswith(a))))
        index = next((i for i, other in enumerate(remaining) if matches(other)), None)
        if index is None:
            return False
        remaining.pop(index)
    return True


def duplicate_statement(db, organization_id, parser, candidates, exclude=None):
    if parser not in ("cmb_pdf_statement", "cmb_html_statement"):
        return None
    opposite = "cmb_html_statement" if parser == "cmb_pdf_statement" else "cmb_pdf_statement"
    for statement in db.scalars(select(MailStatement).where(MailStatement.organization_id == organization_id,
            MailStatement.message_id.not_in(select(MailDeletion.message_id)), MailStatement.parser == opposite, MailStatement.reason != "duplicate_statement").order_by(MailStatement.parsed_at)):
        if statement.id == exclude:
            continue
        rows = [json.loads(row.candidate_json) for row in db.scalars(select(StatementTransaction).where(StatementTransaction.statement_id == statement.id))]
        if same_statement(candidates, rows):
            return statement.id
    return None


def parse_cached(message_id: str, factory=SessionLocal):
    from app.consumption.mailbox import cipher
    with factory() as db:
        # Hold the short database transaction throughout local parsing. No network requests.
        claimed = db.execute(update(MailboxMessage).where(
            MailboxMessage.id == message_id,
            MailboxMessage.organization_id.in_(select(Organization.id).where(Organization.deleted_at.is_(None))),
            MailboxMessage.status.in_(("pending_parse", "parse_queued")),
        ).values(status="parsing"))
        if claimed.rowcount != 1:
            db.rollback()
            return
        message = db.get(MailboxMessage, message_id)
        message_org = message.organization_id
        existing = db.scalar(select(MailStatement).where(MailStatement.message_id == message_id))
        if existing:
            if db.scalar(select(StatementTransaction.id).where(StatementTransaction.statement_id == existing.id)):
                message.status = "needs_review"
                db.commit()
                return
            db.delete(existing)
            db.flush()
        raw = None
        try:
            raw = cipher().decrypt(message.encrypted_source.encode())
            from app.consumption.automatic import AutomaticMailSource
            source = db.get(AutomaticMailSource, message_id)
            result = parse_message(raw, bank=source.bank if source else None)
        except InvalidToken:
            from app.consumption.parsers import ParseResult
            result = ParseResult(reason="decryption_failed")
        except Exception:  # noqa: BLE001 - isolate untrusted parser input; expose no private exception text
            # Diagnostics never include decoder/parser exceptions or private message content.
            from app.consumption.parsers import ParseResult
            result = ParseResult(reason="malformed_message")
        db.execute(update(Organization).where(Organization.id == message.organization_id).values(name=Organization.name))
        duplicate_id = duplicate_statement(db, message.organization_id, result.parser, result.transactions)
        if duplicate_id:
            result.reason = "duplicate_statement"
        statement = MailStatement(organization_id=message.organization_id, message_id=message.id,
            parser=result.parser, parser_version=result.version, reason=result.reason,
            content_hash=hashlib.sha256(raw if raw is not None else message.encrypted_source.encode()).hexdigest())
        db.add(statement)
        db.flush()
        for index, candidate in enumerate(result.transactions):
            if duplicate_id:
                candidate["duplicate_statement_id"] = duplicate_id
            key = fingerprint(candidate)
            duplicate = db.scalar(select(StatementTransaction.id).where(
                StatementTransaction.organization_id == message.organization_id,
                StatementTransaction.fingerprint == key,
                StatementTransaction.statement_id != statement.id,
            ))
            if result.parser == "cmb_pdf_statement":
                # PDF text can truncate merchant names. Check the stable fields too.
                for previous in db.scalars(select(StatementTransaction).where(StatementTransaction.organization_id == message.organization_id, StatementTransaction.statement_id != statement.id)):
                    other = json.loads(previous.candidate_json)
                    if all(other.get(k) == candidate.get(k) for k in ("occurred_on", "currency", "card_tail", "kind")) and other.get("amount") and candidate.get("amount") and Decimal(other["amount"]) == Decimal(candidate["amount"]):
                        duplicate = True
                        break
            if duplicate:
                candidate["issues"].append("possible_duplicate")
            db.add(StatementTransaction(organization_id=message.organization_id,
                statement_id=statement.id, position=index, candidate_json=json.dumps(candidate, ensure_ascii=False),
                fingerprint=key,
                status="ignored" if duplicate_id else "non_consumption" if candidate.get("kind") == "repayment" else "pending"))
        message.status = "parsed" if duplicate_id or result.reason == "no_transactions" else "needs_review" if result.transactions else "unsupported"
        db.commit()
    auto_confirm_pending(message_org, factory)


def parse_pending(organization_id: str | None = None, factory=SessionLocal):
    with factory() as db:
        query = select(MailboxMessage.id).where(MailboxMessage.status.in_(("pending_parse", "parse_queued")), MailboxMessage.organization_id.in_(select(Organization.id).where(Organization.deleted_at.is_(None))))
        if organization_id:
            query = query.where(MailboxMessage.organization_id == organization_id)
        ids = list(db.scalars(query.order_by(MailboxMessage.id).limit(50)))
    for message_id in ids:
        parse_cached(message_id, factory)
    auto_confirm_pending(organization_id, factory)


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
    statements = list(db.scalars(select(MailStatement).where(MailStatement.organization_id == actor.organization_id, MailStatement.message_id.not_in(select(MailDeletion.message_id)))
                                  .order_by(MailStatement.parsed_at.desc(), MailStatement.id)))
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
    result.sort(key=lambda row: (row["end_date"] or "", row["parsed_at"], row["id"]), reverse=True)
    return result[offset:offset + limit]


@router.get("/review-summary")
def review_summary(actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    counts = dict(db.execute(select(StatementTransaction.status, func.count()).where(
        StatementTransaction.organization_id == actor.organization_id,
        StatementTransaction.statement_id.in_(select(MailStatement.id).where(MailStatement.message_id.not_in(select(MailDeletion.message_id)))),
    ).group_by(StatementTransaction.status)).all())
    messages = dict(db.execute(select(MailboxMessage.status, func.count()).where(
        MailboxMessage.organization_id == actor.organization_id,
    ).group_by(MailboxMessage.status)).all())
    return {"statements": db.scalar(select(func.count()).select_from(MailStatement).where(MailStatement.organization_id == actor.organization_id, MailStatement.message_id.not_in(select(MailDeletion.message_id)))),
        "pending": counts.get("pending", 0), "confirmed": counts.get("confirmed", 0),
        "non_consumption": counts.get("non_consumption", 0), "ignored": counts.get("ignored", 0),
        "unsupported": messages.get("unsupported", 0),
        "parsed": sum(messages.get(state, 0) for state in ("parsed", "needs_review")),
        "failed": sum(count for state, count in messages.items() if state not in ("parsed", "needs_review", "pending_parse", "parse_queued", "parsing", "deleted")),
        "processing": sum(messages.get(state, 0) for state in ("pending_parse", "parse_queued", "parsing"))}


@router.get("/deleted-messages")
def deleted_messages(actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    return [{"message_id": value.message_id, "deleted_at": value.deleted_at} for value in db.scalars(
        select(MailDeletion).where(MailDeletion.organization_id == actor.organization_id).order_by(MailDeletion.deleted_at.desc()))]


@router.delete("/statements/{statement_id}", status_code=204)
def delete_statement(statement_id: str, actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    db.execute(update(Organization).where(Organization.id == actor.organization_id).values(name=Organization.name))
    statement = db.get(MailStatement, statement_id)
    if not statement or statement.organization_id != actor.organization_id:
        raise HTTPException(404, "statement_not_found")
    if db.get(MailDeletion, statement.message_id):
        return
    rows = list(db.scalars(select(StatementTransaction).where(StatementTransaction.statement_id == statement.id)))
    ids = [row.consumption_id for row in rows if row.consumption_id]
    # A refund from another source must not be left pointing at a removed expense.
    external = db.scalar(select(Consumption.id).join(RefundLink, RefundLink.refund_id == Consumption.id).where(
        RefundLink.original_id.in_(ids), Consumption.id.not_in(ids), Consumption.deleted_at.is_(None)))
    if external:
        raise HTTPException(409, "mail_has_external_refunds")
    for consumption in db.scalars(select(Consumption).where(Consumption.id.in_(ids), Consumption.deleted_at.is_(None))):
        before = ConsumptionRead.model_validate(consumption).model_dump_json()
        consumption.deleted_at = utc_now()
        consumption.version += 1
        record(db, actor.organization_id, actor.user_id, consumption.id, "consumption.mail.retract", before=before)
    message = db.get(MailboxMessage, statement.message_id)
    db.add(MailDeletion(message_id=message.id, organization_id=actor.organization_id,
        deleted_by=actor.user_id, previous_status=message.status))
    message.status = "deleted"
    record(db, actor.organization_id, actor.user_id, message.id, "mailbox.delete",
        after=json.dumps({"statement_id": statement.id, "retracted_consumptions": ids}))
    db.commit()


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


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    action: str = Field(pattern=r"^(confirm|ignore)$")
    occurred_on: date | None = None
    amount: Decimal | None = Field(default=None, gt=0, max_digits=19, decimal_places=4)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    kind: str | None = Field(default=None, pattern=r"^(expense|refund)$")
    merchant: str | None = Field(default=None, max_length=160)
    accept_duplicate: bool = False
    original_consumption_id: str | None = None


MATCH_AMOUNT = Query(None, gt=0, max_digits=19, decimal_places=4)


@router.get("/transactions/{transaction_id}/refund-matches")
def refund_matches(transaction_id: str, amount: Decimal | None = MATCH_AMOUNT,
                   currency: str | None = Query(None, pattern=r"^[A-Z]{3}$"),
                   occurred_on: date | None = None, merchant: str | None = Query(None, max_length=160),
                   actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    row = db.scalar(select(StatementTransaction).where(StatementTransaction.id == transaction_id,
        StatementTransaction.organization_id == actor.organization_id))
    if not row:
        raise HTTPException(404, "statement_not_found")
    candidate = json.loads(row.candidate_json)
    amount = amount if amount is not None else candidate.get("amount")
    currency = currency or candidate.get("currency")
    occurred_on = occurred_on or candidate.get("occurred_on")
    merchant = merchant if merchant is not None else candidate.get("merchant", "")
    if not amount or not currency or not occurred_on:
        return {"recommended_id": None, "ambiguous": False, "matches": []}
    from app.consumption.refund_matching import suggestions
    return suggestions(db, actor.organization_id, Decimal(amount), currency,
                       date.fromisoformat(occurred_on) if isinstance(occurred_on, str) else occurred_on, merchant)


@router.post("/transactions/{transaction_id}/review")
def review_transaction(transaction_id: str, payload: ReviewInput,
                       actor: Membership = ADMINISTRATOR, db: Session = DATABASE):
    try:
        return apply_review(transaction_id, payload, actor, db)
    except Exception:
        db.rollback()
        raise


def apply_review(transaction_id, payload, actor, db, automatic=False):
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
    if db.get(MailDeletion, db.get(MailStatement, row.statement_id).message_id):
        raise HTTPException(409, "mail_deleted")
    candidate = json.loads(row.candidate_json)
    if payload.action == "ignore":
        row.status = "ignored"
    else:
        values = {**candidate, **payload.model_dump(exclude_none=True, exclude={"version", "action", "accept_duplicate", "account_id", "original_consumption_id"})}
        if not all(values.get(key) for key in ("occurred_on", "amount", "currency")) or values.get("kind") not in ("expense", "refund"):
            raise HTTPException(422, "transaction_fields_required")
        occurred = date.fromisoformat(values["occurred_on"]) if isinstance(values["occurred_on"], str) else values["occurred_on"]
        amount = Decimal(values["amount"])
        accounting = occurred
        original = None
        if values["kind"] == "refund":
            original = db.scalar(select(Consumption).where(
                Consumption.id == payload.original_consumption_id,
                Consumption.organization_id == actor.organization_id,
                Consumption.kind == "expense", Consumption.status == "confirmed",
                Consumption.deleted_at.is_(None), Consumption.currency == values["currency"],
            ))
            if not original:
                raise HTTPException(422, "original_consumption_required")
            changed = db.execute(update(Consumption).where(
                Consumption.id == original.id, Consumption.deleted_at.is_(None),
                Consumption.kind == "expense", Consumption.status == "confirmed",
                Consumption.currency == values["currency"],
            ).values(version=Consumption.version + 1))
            if changed.rowcount != 1:
                raise HTTPException(409, "original_consumption_required")
            db.refresh(original)
            if occurred < original.occurred_on:
                raise HTTPException(422, "refund_before_expense")
            if amount > original.amount - refunded(db, original.id):
                raise HTTPException(422, "refund_exceeds_remaining")
            accounting = original.accounting_on
        duplicate = db.scalar(select(Consumption.id).where(
            Consumption.organization_id == actor.organization_id, Consumption.occurred_on == occurred,
            Consumption.amount == amount, Consumption.currency == values["currency"],
            Consumption.kind == values["kind"], Consumption.merchant == values.get("merchant", ""),
            Consumption.id.not_in(select(StatementTransaction.consumption_id).where(
                StatementTransaction.statement_id == row.statement_id,
                StatementTransaction.consumption_id.is_not(None),
            )) if automatic else True,
        ))
        if (duplicate or "possible_duplicate" in candidate.get("issues", [])) and not payload.accept_duplicate:
            raise HTTPException(409, "possible_duplicate")
        item = Consumption(organization_id=actor.organization_id, created_by=actor.user_id,
            occurred_on=occurred, occurred_time=time.fromisoformat(values["occurred_time"]) if values.get("occurred_time") else None,
            accounting_on=accounting, amount=amount, currency=values["currency"],
            kind=values["kind"], merchant=values.get("merchant", ""), source="mail", status="confirmed")
        db.add(item)
        db.flush()
        row.consumption_id, row.status = item.id, "confirmed"
        if original:
            db.add(RefundLink(refund_id=item.id, original_id=original.id, organization_id=actor.organization_id))
            from app.distribution.service import inherit_refund_distribution
            inherit_refund_distribution(db, actor, original.id, [item.id])
        record(db, actor.organization_id, actor.user_id, item.id, "consumption.mail.auto_confirm" if automatic else "consumption.mail.confirm",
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


def auto_confirm_pending(organization_id=None, factory=SessionLocal):
    with factory() as db:
        query = select(StatementTransaction).where(StatementTransaction.organization_id.in_(select(Organization.id).where(Organization.deleted_at.is_(None))), StatementTransaction.status == "pending", StatementTransaction.statement_id.in_(select(MailStatement.id).where(MailStatement.message_id.not_in(select(MailDeletion.message_id)))))
        if organization_id:
            query = query.where(StatementTransaction.organization_id == organization_id)
        rows = list(db.scalars(query.order_by(StatementTransaction.id)))
        for row in rows:
            candidate = json.loads(row.candidate_json)
            if candidate.get("kind") != "expense" or set(candidate.get("issues", [])) - {"account_required"}:
                continue
            actor = db.scalar(select(Membership).where(Membership.organization_id == row.organization_id,
                                                       Membership.role == "admin").order_by(Membership.user_id))
            if not actor:
                continue
            try:
                apply_review(row.id, ReviewInput(version=row.version, action="confirm"), actor, db, automatic=True)
            except HTTPException as error:
                db.rollback()
                if error.detail == "possible_duplicate":
                    current = db.get(StatementTransaction, row.id)
                    value = json.loads(current.candidate_json)
                    if "possible_duplicate" not in value.get("issues", []):
                        value.setdefault("issues", []).append("possible_duplicate")
                        current.candidate_json = json.dumps(value, ensure_ascii=False)
                        db.commit()
