import asyncio
from datetime import date
import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from test_core_flow import client, organization, register
from test_mail_parsing import parsing_context as context, statement_mail  # noqa: F401
from app.consumption import automatic as jobs
from app.consumption.mailbox import MailboxConnection, cipher
from app.consumption.mailbox_jobs import MailboxMessage, MailboxPolling, MailboxSchedule
from app.consumption.mail_parsing import MailStatement
from app.consumption.models import Consumption
from app.core.database import utc_now
from app.identity.models import Membership


def test_multiple_automatic_items_defaults_versions_and_admin(context, monkeypatch):
    application, db = context
    dispatched = []
    monkeypatch.setattr(jobs, "poll_item", lambda item_id: dispatched.append(item_id))

    async def scenario():
        async with client(application) as owner, client(application) as member:
            await register(owner)
            org = await organization(owner)
            member_id = await register(member, "automatic-member@example.test")
            db.add(Membership(organization_id=org, user_id=member_id))
            db.commit()
            path = f"/api/v1/organizations/{org}/automatic-bookkeeping"
            assert (await member.get(path)).status_code == 403
            options = (await owner.get(path + "/options")).json()
            assert options["cron"] == "0 0 1 * *"
            assert options["banks"][0]["senders"][0]["address"] == "ccsvc@message.cmbchina.com"
            credentials = {"email": "123@qq.com", "authorization_code": "private-code", "version": 0}
            assert (await owner.post(path, json=credentials)).status_code == 422
            payload = {**credentials, "provider": "qq", "bank": "cmb"}
            first = await owner.post(path, json=payload)
            assert first.status_code == 201, first.text
            item = first.json()
            assert "since" not in item and "private-code" not in first.text
            assert item["senders"] == options["banks"][0]["senders"]
            assert db.get(jobs.AutomaticItem, item["id"]).encrypted_code != "private-code"
            assert (await owner.post(path, json=payload)).status_code == 409
            second = await owner.post(path, json={**payload, "email": "456@qq.com"})
            assert second.status_code == 201
            assert len((await owner.get(path)).json()) == 2
            assert (await member.post(path + f"/{item['id']}/pull", json={"version": 1})).status_code == 403
            changed = await owner.put(path + "/" + item["id"], json={"email": "123@qq.com", "provider": "qq", "bank": "cmb", "version": 1,
                "polling_enabled": True, "cron": "0 0 1 * *"})
            assert changed.status_code == 200 and changed.json()["next_run_at"]
            probes = []
            class FakeConnection:
                def logout(self):
                    pass
            def connect(email, code):
                probes.append((email, code))
                return FakeConnection()
            monkeypatch.setitem(jobs.MAIL_PROVIDERS, "qq", {"host": "imap.qq.com", "port": 993, "open": connect})
            verified = await owner.post(path + f"/{item['id']}/test", json={"email": "123@qq.com", "provider": "qq", "bank": "cmb", "version": 2})
            assert verified.json()["ok"] and probes[-1] == ("123@qq.com", "private-code")
            assert (await owner.get(path + "/" + item["id"])).json()["verification_result"] == "connected"
            assert (await owner.post(path + "/test", json={**payload, "email": "unsaved@qq.com"})).json()["ok"]
            assert len((await owner.get(path)).json()) == 2
            assert (await owner.put(path + "/" + item["id"], json={**payload, "version": 1})).status_code == 409
            assert (await owner.post(path + f"/{item['id']}/pull", json={"version": 1})).status_code == 409
            queued = await owner.post(path + f"/{item['id']}/pull", json={"version": 2})
            assert queued.status_code == 202 and queued.json()["queued"]
            assert dispatched == [item["id"]]
            assert (await owner.post(path + f"/{item['id']}/pull", json={"version": 2})).status_code == 409
            other_org = await organization(member)
            assert (await member.get(path.replace(org, other_org) + "/" + item["id"])).status_code == 404
    asyncio.run(scenario())


def test_automatic_worker_all_history_transport_and_bank_are_separate(context, monkeypatch):
    application, db = context
    async def setup():
        async with client(application) as owner:
            await register(owner)
            return await organization(owner)
    org = asyncio.run(setup())
    item = jobs.AutomaticItem(organization_id=org, provider="qq", bank="cmb", email="123@qq.com",
        encrypted_code=cipher().encrypt(b"private-code").decode(), requested=True,
        senders_json=json.dumps(jobs.BANKS["cmb"]["senders"]))
    db.add(item)
    db.commit()
    raw = statement_mail()
    calls = []
    class FakeImap:
        def response(self, name):
            return "UIDVALIDITY", [b"77"]
        def uid(self, command, *args):
            calls.append((command, args))
            if command == "search":
                assert args == (None, "FROM", "ccsvc@message.cmbchina.com")  # No SINCE filter.
                return "OK", [b"1"]
            if args[1] == "(RFC822.SIZE)":
                return "OK", [f"1 (RFC822.SIZE {len(raw)})".encode()]
            return "OK", [(b"BODY[]", raw.replace(b"bank@example.test", b"ccsvc@message.cmbchina.com"))]
        def logout(self):
            pass
    monkeypatch.setitem(jobs.MAIL_PROVIDERS, "qq", {"host": "imap.qq.com", "port": 993, "open": lambda email, code: FakeImap()})
    jobs.poll_item(item.id, lambda: Session(db.bind))
    db.expire_all()
    message = db.scalar(select(MailboxMessage))
    assert db.get(jobs.AutomaticMailSource, message.id).bank == "cmb"
    assert db.scalar(select(MailStatement)).parser == "cmb_html_statement"
    assert db.scalar(select(func.count()).select_from(Consumption)) == 2
    assert db.get(jobs.AutomaticItem, item.id).last_imported == 1
    item = db.get(jobs.AutomaticItem, item.id)
    item.requested = True
    db.commit()
    jobs.poll_item(item.id, lambda: Session(db.bind))
    assert db.scalar(select(func.count()).select_from(MailboxMessage)) == 1
    assert db.scalar(select(func.count()).select_from(Consumption)) == 2


def test_legacy_configuration_migrates_once_without_reimport(context):
    application, db = context
    async def setup():
        async with client(application) as owner:
            await register(owner)
            return await organization(owner)
    org = asyncio.run(setup())
    encrypted = cipher().encrypt(b"private-code").decode()
    db.add(MailboxConnection(organization_id=org, email="123@qq.com", encrypted_code=encrypted, version=7))
    db.add(MailboxPolling(organization_id=org, enabled=True, since=date(2020, 1, 1),
        senders_json='[{"address":"custom@example.test","note":"custom"}]', next_run_at=utc_now()))
    db.add(MailboxSchedule(organization_id=org, cron="0 6 1 * *"))
    db.commit()
    jobs.migrate_legacy(db)
    item = db.scalar(select(jobs.AutomaticItem))
    assert item.version == 7 and item.encrypted_code == encrypted
    assert item.enabled and item.cron == "0 6 1 * *"
    assert json.loads(item.senders_json)[0]["address"] == "custom@example.test"
    assert db.get(MailboxPolling, org).enabled is False
    jobs.migrate_legacy(db)
    assert db.scalar(select(func.count()).select_from(jobs.AutomaticItem)) == 1
