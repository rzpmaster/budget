"""Initialize a fresh database explicitly: python -m app.migrate."""
from app.consumption.automatic import AutomaticItem, AutomaticMailSource, LegacyAutomaticMigration, migrate_legacy  # noqa: F401
from app.consumption.mail_parsing import BankAccount, MailStatement, StatementTransaction, MailDeletion  # noqa: F401
from app.consumption.refunds import RefundLink  # noqa: F401
from app.consumption.models import Consumption  # noqa: F401
from app.consumption.mailbox import MailboxConnection  # noqa: F401
from app.consumption.mailbox_jobs import MailboxPolling, MailboxMessage, MailboxSchedule, DEFAULT_CRON, next_run  # noqa: F401
from app.budget.models import AnnualBudget, BudgetItem, MonthlyAllocation  # noqa: F401
from app.budget.flatten import FlatBudgetMigration, flatten_budgets  # noqa: F401
from app.budget.service import migrate_shared_budget_tags
from app.distribution.models import Distribution  # noqa: F401
from app.distribution.classification import ExpenseTag, MerchantTagRule, ExpenseTagOverride, ExpenseTagLink, BudgetExpenseTag  # noqa: F401
from app.distribution.classification import RULE_KEYWORD_MAX_LENGTH, SharedBudgetRoute, migrate_shared_routes
from app.distribution.default_rules import seed_existing_organizations
from app.core.audit import AuditEvent  # noqa: F401
from app.core.database import Base, engine, SessionLocal
from sqlalchemy import select, inspect, text
from app.identity.models import LoginSession, Membership, Organization, User, Invitation  # noqa: F401


def migrate_mailbox_schedules(db):
    for polling in db.scalars(select(MailboxPolling)):
        if not db.get(MailboxSchedule, polling.organization_id):
            db.add(MailboxSchedule(organization_id=polling.organization_id, cron=DEFAULT_CRON))
            polling.next_run_at = next_run(DEFAULT_CRON, db.get(Organization, polling.organization_id).timezone) if polling.enabled else None
    db.commit()


def migrate_rule_keyword_length(database_engine):
    if database_engine.dialect.name != "postgresql":
        return
    columns = inspect(database_engine).get_columns("merchant_tag_rules")
    keyword_type = next(column["type"] for column in columns if column["name"] == "keyword")
    length = getattr(keyword_type, "length", None)
    if length is not None and length < RULE_KEYWORD_MAX_LENGTH:
        with database_engine.begin() as connection:
            connection.execute(text(
                f"ALTER TABLE merchant_tag_rules ALTER COLUMN keyword TYPE VARCHAR({RULE_KEYWORD_MAX_LENGTH})"
            ))


def migrate_expense_tag_groups(database_engine):
    columns = {column["name"] for column in inspect(database_engine).get_columns("expense_tags")}
    if "group_key" not in columns:
        with database_engine.begin() as connection:
            connection.execute(text("ALTER TABLE expense_tags ADD COLUMN group_key VARCHAR(32) NULL"))


def migrate_expense_tag_layout_order(database_engine):
    if database_engine.dialect.name != "postgresql":
        return
    columns = inspect(database_engine).get_columns("expense_tag_layouts")
    order_type = next(column["type"] for column in columns if column["name"] == "group_order")
    if getattr(order_type, "length", None) is not None:
        with database_engine.begin() as connection:
            connection.execute(text("ALTER TABLE expense_tag_layouts ALTER COLUMN group_order TYPE TEXT"))


def migrate_budget_tag_groups(database_engine):
    if "group_key" not in {column["name"] for column in inspect(database_engine).get_columns("budget_tags")}:
        with database_engine.begin() as connection:
            connection.execute(text("ALTER TABLE budget_tags ADD COLUMN group_key VARCHAR(32) NULL"))
    if "group_order" not in {column["name"] for column in inspect(database_engine).get_columns("annual_budgets")}:
        with database_engine.begin() as connection:
            connection.execute(text("ALTER TABLE annual_budgets ADD COLUMN group_order TEXT NOT NULL DEFAULT '[]'"))


def backfill_consumption_time(db):
    """Recover source times only when the parsed row still matches the saved fact."""
    import json
    from datetime import time
    from cryptography.fernet import InvalidToken
    from app.consumption.mailbox import cipher
    from app.consumption.parsers import parse_message
    from app.consumption.mail_parsing import fingerprint

    rows = db.execute(select(StatementTransaction, MailStatement, MailboxMessage, Consumption)
        .join(MailStatement, StatementTransaction.statement_id == MailStatement.id)
        .join(MailboxMessage, MailStatement.message_id == MailboxMessage.id)
        .join(Consumption, StatementTransaction.consumption_id == Consumption.id)
        .where(Consumption.occurred_time.is_(None), Consumption.source == "mail"))
    parsed = {}
    for transaction, statement, message, consumption in rows:
        if statement.id not in parsed:
            try:
                parsed[statement.id] = parse_message(cipher().decrypt(message.encrypted_source.encode())).transactions
            except InvalidToken:
                parsed[statement.id] = []
        candidates = parsed[statement.id]
        if transaction.position >= len(candidates):
            continue
        candidate = candidates[transaction.position]
        if (not candidate.get("occurred_time") or fingerprint(candidate) != transaction.fingerprint
            or candidate.get("occurred_on") != consumption.occurred_on.isoformat()):
            continue
        consumption.occurred_time = time.fromisoformat(candidate["occurred_time"])
        saved = json.loads(transaction.candidate_json)
        saved["occurred_time"] = candidate["occurred_time"]
        transaction.candidate_json = json.dumps(saved, ensure_ascii=False)
    db.flush()


def migrate_consumption_time(database_engine):
    columns = {column["name"] for column in inspect(database_engine).get_columns("consumptions")}
    if "occurred_time" not in columns:
        with database_engine.begin() as connection:
            connection.execute(text("ALTER TABLE consumptions ADD COLUMN occurred_time TIME NULL"))
        return True
    return False


if __name__ == "__main__":
    Base.metadata.create_all(engine)
    added_consumption_time = migrate_consumption_time(engine)
    migrate_rule_keyword_length(engine)
    migrate_expense_tag_groups(engine)
    migrate_expense_tag_layout_order(engine)
    migrate_budget_tag_groups(engine)
    columns = {column["name"] for column in inspect(engine).get_columns("automatic_bookkeeping_items")}
    if "recent_only" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE automatic_bookkeeping_items ADD COLUMN recent_only BOOLEAN NOT NULL DEFAULT TRUE"))
    if "deleted_at" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE automatic_bookkeeping_items ADD COLUMN deleted_at TIMESTAMP NULL"))
    if "deleted_at" not in {column["name"] for column in inspect(engine).get_columns("organizations")}:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE organizations ADD COLUMN deleted_at TIMESTAMP NULL"))
    with SessionLocal() as db:
        migrate_mailbox_schedules(db)
        migrate_legacy(db)
        flatten_budgets(db)
        migrate_shared_budget_tags(db)
        migrate_shared_routes(db)
        seed_existing_organizations(db)
        db.commit()
