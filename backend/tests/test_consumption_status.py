import asyncio
from test_core_flow import context, client, organization, register


def test_ignore_and_include_preserve_record_and_update_totals(context):
    application, db = context
    async def scenario():
        async with client(application) as owner:
            await register(owner)
            org = await organization(owner)
            base = f"/api/v1/organizations/{org}"
            item = (await owner.post(base + "/consumptions", json={"amount":"25.50", "occurred_on":"2026-01-05"})).json()
            path = base + f"/consumptions/{item['id']}/status"
            ignored = await owner.put(path, json={"version":1, "status":"ignored"})
            assert ignored.status_code == 200
            assert ignored.json()["status"] == "ignored"
            assert len((await owner.get(base + "/consumptions")).json()) == 1
            summary = (await owner.get(base + "/analysis/overview?year=2026&month=1&currency=CNY")).json()
            assert float(summary["annual"]["net"]) == 0
            assert (await owner.put(path, json={"version":1,"status":"confirmed"})).status_code == 409
            assert (await owner.put(path, json={"version":2,"status":"pending"})).status_code == 422
            restored = await owner.put(path, json={"version":2,"status":"confirmed"})
            assert restored.status_code == 200
            summary = (await owner.get(base + "/analysis/overview?year=2026&month=1&currency=CNY")).json()
            assert float(summary["annual"]["net"]) == 25.50
    asyncio.run(scenario())


def test_ignoring_imported_consumption_updates_statement_status(context):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from app.consumption.mail_parsing import parse_cached, StatementTransaction
    from app.consumption.mailbox_jobs import MailboxMessage
    from app.consumption.mailbox import cipher
    from test_mail_parsing import statement_mail
    application, db = context
    async def scenario():
        async with client(application) as owner:
            await register(owner)
            org = await organization(owner)
            message = MailboxMessage(organization_id=org, mailbox_email="123@qq.com", uid_validity="1", uid="1", encrypted_source=cipher().encrypt(statement_mail()).decode())
            db.add(message)
            db.commit()
            parse_cached(message.id, lambda: Session(db.bind))
            db.expire_all()
            transaction = db.scalar(select(StatementTransaction).where(StatementTransaction.status == "confirmed"))
            base = f"/api/v1/organizations/{org}"
            result = await owner.put(base + f"/consumptions/{transaction.consumption_id}/status", json={"version":1,"status":"ignored"})
            assert result.status_code == 200
            db.expire_all()
            assert db.get(StatementTransaction, transaction.id).status == "ignored"
    asyncio.run(scenario())
