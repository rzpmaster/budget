"""Initialize a fresh database explicitly: python -m app.migrate."""
from app.consumption.models import Consumption  # noqa: F401
from app.consumption.mailbox import MailboxConnection  # noqa: F401
from app.consumption.mailbox_jobs import MailboxPolling, MailboxMessage  # noqa: F401
from app.budget.models import AnnualBudget, BudgetItem, MonthlyAllocation  # noqa: F401
from app.distribution.models import Distribution  # noqa: F401
from app.core.audit import AuditEvent  # noqa: F401
from app.core.database import Base, engine
from app.identity.models import LoginSession, Membership, Organization, User  # noqa: F401


if __name__ == "__main__":
    Base.metadata.create_all(engine)
