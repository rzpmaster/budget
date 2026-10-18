"""Initialize a fresh database explicitly: python -m app.migrate."""
from app.consumption.automatic import AutomaticItem, AutomaticMailSource, LegacyAutomaticMigration, migrate_legacy  # noqa: F401
from app.consumption.mail_parsing import BankAccount, MailStatement, StatementTransaction, MailDeletion  # noqa: F401
from app.consumption.refunds import RefundLink  # noqa: F401
from app.consumption.models import Consumption  # noqa: F401
from app.consumption.mailbox import MailboxConnection  # noqa: F401
from app.consumption.mailbox_jobs import MailboxPolling, MailboxMessage, MailboxSchedule, DEFAULT_CRON, next_run  # noqa: F401
from app.budget.models import AnnualBudget, BudgetItem, MonthlyAllocation  # noqa: F401
from app.budget.flatten import FlatBudgetMigration, flatten_budgets  # noqa: F401
from app.distribution.models import Distribution  # noqa: F401
from app.distribution.classification import ExpenseTag, MerchantTagRule, ExpenseTagOverride, ExpenseTagLink, BudgetExpenseTag  # noqa: F401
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


if __name__ == "__main__":
    Base.metadata.create_all(engine)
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
