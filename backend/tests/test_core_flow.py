import asyncio
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine, event

from app.core.audit import AuditEvent
from app.consumption.models import Consumption
from app.core.database import Base, get_db
from app.identity.models import Membership, User
from app.main import create_app


@pytest.fixture
def context(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "default_rules_enabled", False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        application = create_app()

        async def database():
            yield db

        application.dependency_overrides[get_db] = database
        yield application, db
    engine.dispose()


def client(application):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=application),
                             base_url="http://testserver")


async def register(api, email="owner@example.test"):
    result = await api.post("/api/v1/auth/register", json={
        "email": email, "password": "long-password-123",
    })
    assert result.status_code == 201, result.text
    assert "httponly" in result.headers["set-cookie"].lower()
    return result.json()["id"]


async def organization(api, name="家庭"):
    result = await api.post("/api/v1/organizations", json={"name": name})
    assert result.status_code == 201, result.text
    return result.json()["id"]


def test_registration_does_not_join_existing_organizations(context):
    application, db = context

    async def scenario():
        async with client(application) as owner, client(application) as stranger:
            owner_id = await register(owner)
            organization_id = await organization(owner)
            await register(stranger, "stranger@example.test")
            assert (await stranger.get("/api/v1/organizations")).json() == []
            path = f"/api/v1/organizations/{organization_id}/consumptions"
            assert (await stranger.get(path)).status_code == 403
            assert (await stranger.post(path, json={"amount": "10"})).status_code == 403
            assert db.get(User, owner_id).password_hash != "long-password-123"
            assert (await owner.get("/api/v1/auth/me")).status_code == 200

    asyncio.run(scenario())


def test_deployment_authority_is_independent_of_ledger_role(context, monkeypatch):
    from app.core.config import settings
    from app.identity import updates

    application, db = context
    version = "b" * 40
    monkeypatch.setattr(settings, "super_admin_ids", "")
    monkeypatch.setattr(settings, "image_tag", "latest")
    monkeypatch.setattr(settings, "updater_url", "http://updater:8080/v1/update")
    monkeypatch.setattr(settings, "updater_token", None)
    monkeypatch.setattr(updates, "_revision", lambda _: pytest.fail("unauthorized registry call"))

    async def scenario():
        async with client(application) as owner, client(application) as member, client(application) as guest:
            owner_id = await register(owner)
            org = await organization(owner)
            member_id = await register(member, "member@example.test")
            db.add(Membership(organization_id=org, user_id=member_id, role="member"))
            db.commit()
            path = f"/api/v1/organizations/{org}/system/update"
            assert (await guest.get(path)).status_code == 401
            assert (await owner.get("/api/v1/auth/me")).json()["is_super_admin"] is False
            assert (await owner.post(path, json={"version": version})).status_code == 403
            monkeypatch.setattr(settings, "super_admin_ids", f" {member_id} ")
            assert (await member.get("/api/v1/auth/me")).json()["is_super_admin"] is True
            for url in (path, path + "/status"):
                assert (await owner.get(url)).status_code == 403
            assert (await owner.post(path, json={"version": version, "user_id": member_id})).status_code == 403
            assert (await member.get(path)).status_code == 503
            assert (await member.post(path, json={"version": version})).status_code == 503
            assert (await member.post(path, json={"version": version},
                                      headers={"origin": "https://untrusted.invalid"})).status_code == 403
            assert (await member.get(f"/api/v1/organizations/{org}/members")).status_code == 403
            assert db.scalar(select(AuditEvent).where(AuditEvent.action == "system.update")) is None
            assert owner_id != member_id

    asyncio.run(scenario())


def test_update_requires_a_matching_published_pair_and_handles_failure(context, monkeypatch):
    from io import BytesIO
    from pydantic import SecretStr
    from app.core.config import settings
    from app.identity import updates

    application, db = context
    current, target = "a" * 40, "b" * 40
    monkeypatch.setattr(settings, "image_tag", current)
    monkeypatch.setattr(settings, "app_version", current)
    monkeypatch.setattr(settings, "updater_url", "http://updater:8080/v1/update")
    monkeypatch.setattr(settings, "updater_token", SecretStr("test-only"))
    monkeypatch.setattr(updates, "_failed_version", None)
    monkeypatch.setattr(updates, "_revision", lambda _: target)
    monkeypatch.setattr(updates, "running_web_version", lambda: current)
    calls = []

    def updater(request, timeout):
        assert request.full_url == settings.updater_url
        assert request.get_header("Authorization") == "Bearer test-only"
        calls.append(request.method)
        if len(calls) == 1:
            raise ConnectionRefusedError()
        return BytesIO()

    monkeypatch.setattr(updates, "urlopen", updater)

    async def scenario():
        async with client(application) as api:
            uid = await register(api)
            monkeypatch.setattr(settings, "super_admin_ids", uid)
            org = await organization(api)
            path = f"/api/v1/organizations/{org}/system/update"
            assert (await api.get(path)).status_code == 503
            monkeypatch.setattr(settings, "image_tag", "latest")
            monkeypatch.setattr(updates, "_revision", lambda image: current if image == settings.api_image else target)
            assert (await api.post(path, json={"version": target})).status_code == 409
            monkeypatch.setattr(updates, "_revision", lambda _: current)
            assert (await api.post(path, json={"version": current})).json()["detail"] == "already_current"
            monkeypatch.setattr(updates, "_revision", lambda _: target)
            assert (await api.get(path)).json() == {"version": target, "api_version": current, "web_version": current}
            assert (await api.post(path, json={"version": current})).json()["detail"] == "release_changed"
            assert not calls
            assert (await api.post(path, json={"version": target})).status_code == 202
            assert (await api.get(path + "/status")).json()["failed_version"] == target
            assert (await api.post(path, json={"version": target})).status_code == 202
            assert (await api.get(path + "/status")).json()["failed_version"] is None
            assert calls == ["POST", "POST"]
            assert db.scalar(select(AuditEvent).where(AuditEvent.action == "system.update")).actor_id == uid

    asyncio.run(scenario())


def test_minimal_consumption_without_budget_account_or_description(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            user_id = await register(api)
            organization_id = await organization(api)
            path = f"/api/v1/organizations/{organization_id}/consumptions"
            result = await api.post(path, json={"amount": "12.3456"})
            assert result.status_code == 201, result.text
            item = result.json()
            assert item["occurred_on"] == str(datetime.now(ZoneInfo("Asia/Shanghai")).date())
            assert item["accounting_on"] == item["occurred_on"]
            assert Decimal(item["amount"]) == Decimal("12.3456")
            assert item["description"] == item["merchant"] == ""
            assert item["currency"] == "CNY" and item["created_by"] == user_id
            assert len((await api.get(path)).json()) == 1
            assert (await api.post(path, json={"amount": "0"})).status_code == 422
            assert (await api.post(path, json={"amount": "1.00001"})).status_code == 422
            assert (await api.post(path, json={"amount": "10", "plan_id": "fake"})).status_code == 422
            events = db.scalars(select(AuditEvent).where(
                AuditEvent.action == "consumption.create",
            )).all()
            assert len(events) == 1 and events[0].actor_id == user_id

    asyncio.run(scenario())


def test_membership_access_and_administrator_only_restore(context):
    application, db = context

    async def scenario():
        async with client(application) as owner, client(application) as member:
            await register(owner)
            organization_id = await organization(owner)
            member_id = await register(member, "member@example.test")
            db.add(Membership(organization_id=organization_id, user_id=member_id))
            db.commit()
            path = f"/api/v1/organizations/{organization_id}/consumptions"
            item = (await owner.post(path, json={"amount": "10"})).json()
            item_path = f"{path}/{item['id']}"
            payload = {"amount": "20", "occurred_on": item["occurred_on"], "version": 1}
            assert (await member.get(path)).status_code == 200
            assert (await member.put(item_path, json=payload)).status_code == 403
            assert (await member.delete(f"{item_path}?version=1")).status_code == 403
            permission = f"/api/v1/organizations/{organization_id}/members/{member_id}/consumption-access"
            assert (await member.put(permission, json={"consumption_access": "edit"})).status_code == 403
            assert (await owner.put(permission, json={"consumption_access": "edit"})).status_code == 200
            assert (await member.put(item_path, json=payload)).status_code == 200
            assert (await member.delete(f"{item_path}?version=2")).status_code == 204
            assert (await member.get(path)).json() == []
            assert (await member.post(f"{item_path}/restore?version=3")).status_code == 403
            restored = await owner.post(f"{item_path}/restore?version=3")
            assert restored.status_code == 200 and restored.json()["version"] == 4
            assert Decimal(restored.json()["amount"]) == Decimal("20")
            assert (await owner.put(permission, json={"consumption_access": "read_only"})).status_code == 200
            assert (await member.delete(f"{item_path}?version=4")).status_code == 403
            own = await member.post(path, json={"amount": "5"})
            assert own.status_code == 201
            assert (await member.delete(f"{path}/{own.json()['id']}?version=1")).status_code == 204

    asyncio.run(scenario())


def test_stale_update_preserves_data_and_does_not_write_audit(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            await register(api)
            organization_id = await organization(api)
            path = f"/api/v1/organizations/{organization_id}/consumptions"
            item = (await api.post(path, json={"amount": "10"})).json()
            payload = {"amount": "20", "occurred_on": item["occurred_on"], "version": 1}
            assert (await api.put(f"{path}/{item['id']}", json=payload)).status_code == 200
            assert (await api.put(f"{path}/{item['id']}", json=payload)).status_code == 409
            assert (await api.delete(f"{path}/{item['id']}?version=1")).status_code == 409
            assert (await api.get(path)).json()[0]["version"] == 2
            events = db.scalars(select(AuditEvent).where(
                AuditEvent.entity_id == item["id"],
            )).all()
            assert len(events) == 2

    asyncio.run(scenario())


def test_same_user_organizations_are_isolated(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            await register(api)
            first, second = await organization(api), await organization(api, "工作室")
            first_path = f"/api/v1/organizations/{first}/consumptions"
            second_path = f"/api/v1/organizations/{second}/consumptions"
            item = (await api.post(first_path, json={"amount": "10"})).json()
            assert (await api.get(second_path)).json() == []
            assert (await api.delete(f"{second_path}/{item['id']}?version=1")).status_code == 404
            assert len((await api.get(first_path)).json()) == 1

    asyncio.run(scenario())


def test_session_revocation_duplicates_and_origin_validation(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            payload = {"email": "owner@example.test", "password": "long-password-123"}
            denied = await api.post("/api/v1/auth/register", json=payload,
                                    headers={"Origin": "https://untrusted.example"})
            assert denied.status_code == 403
            await register(api)
            assert (await api.post("/api/v1/auth/register", json=payload)).status_code == 409
            old_cookie = api.cookies.get("yusuan_session")
            assert (await api.post("/api/v1/auth/logout")).status_code == 204
            assert (await api.get("/api/v1/auth/me")).status_code == 401
            api.cookies.set("yusuan_session", old_cookie)
            assert (await api.get("/api/v1/auth/me")).status_code == 401
            api.cookies.clear()
            assert (await api.post("/api/v1/auth/login", json=payload)).status_code == 200
            assert (await api.post("/api/v1/organizations", json={"name": "bad"},
                                    headers={"Origin": "https://untrusted.example"})).status_code == 403

    asyncio.run(scenario())


def test_frontend_list_filters_use_accounting_year_and_literal_search(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            await register(api)
            org_id = await organization(api)
            path = f"/api/v1/organizations/{org_id}/consumptions"
            first = await api.post(path, json={"amount": "10", "occurred_on": "2027-01-01",
                                                "merchant": "商户 100%", "description": "旅行"})
            assert first.status_code == 201
            other = await api.post(path, json={"amount": "20", "occurred_on": "2028-01-01",
                                                "merchant": "其他商户"})
            assert other.status_code == 201
            assert len((await api.get(path, params={"year": 2027})).json()) == 1
            assert len((await api.get(path, params={"search": "%"})).json()) == 1
            assert len((await api.get(path, params={"year": 2027, "search": "旅行"})).json()) == 1
            assert (await api.get(path, params={"year": 2028, "search": "旅行"})).json() == []
            fact = db.get(Consumption, other.json()["id"])
            fact.accounting_on = date(2027, 12, 1)
            db.commit()
            assert len((await api.get(path, params={"year": 2027})).json()) == 2

    asyncio.run(scenario())


def test_member_listing_requires_admin_and_is_organization_scoped(context):
    application, db = context

    async def scenario():
        async with client(application) as owner, client(application) as member:
            await register(owner)
            org_id = await organization(owner)
            member_id = await register(member, "member@example.test")
            db.add(Membership(organization_id=org_id, user_id=member_id))
            db.commit()
            path = f"/api/v1/organizations/{org_id}/members"
            assert (await member.get(path)).status_code == 403
            result = await owner.get(path)
            assert result.status_code == 200 and len(result.json()) == 2
            assert set(result.json()[0]) == {"user_id", "email", "role", "consumption_access"}
            other = await organization(owner, "第二个组织")
            assert len((await owner.get(f"/api/v1/organizations/{other}/members")).json()) == 1
            assert (await member.get(f"/api/v1/organizations/{other}/members")).status_code == 403

    asyncio.run(scenario())


def test_mailbox_configuration_is_private_encrypted_and_versioned(context, monkeypatch):
    from cryptography.fernet import Fernet
    from app.consumption.mailbox import MailboxConnection

    key = Fernet.generate_key()
    monkeypatch.setenv("MAILBOX_ENCRYPTION_KEY", key.decode())
    application, db = context
    secret = "test-qq-authorization-code"

    async def scenario():
        async with client(application) as owner, client(application) as member, client(application) as other:
            await register(owner)
            org = await organization(owner)
            member_id = await register(member, "member-mail@example.test")
            db.add(Membership(organization_id=org, user_id=member_id, role="member"))
            db.commit()
            await register(other, "other-mail@example.test")
            other_org = await organization(other)
            path = f"/api/v1/organizations/{org}/mailbox"
            assert (await member.get(path)).status_code == 403
            assert (await other.get(path)).status_code == 403
            assert (await owner.get(path)).json()["version"] == 0
            saved = await owner.put(path, json={"email": "12345@qq.com", "authorization_code": secret, "version": 0})
            assert saved.status_code == 200, saved.text
            assert secret not in saved.text
            assert saved.json()["status"] == "configured_unverified"
            assert saved.json()["sync_available"] is True
            stored = db.get(MailboxConnection, org)
            assert stored.encrypted_code != secret
            assert Fernet(key).decrypt(stored.encrypted_code.encode()).decode() == secret
            assert (await other.get(f"/api/v1/organizations/{other_org}/mailbox")).json()["configured"] is False
            assert (await member.put(path, json={"email": "12345@qq.com", "version": 1})).status_code == 403
            assert (await owner.put(path, json={"email": "12345@qq.com", "version": 0})).status_code == 409
            assert (await owner.put(path, json={"email": "12345@qq.com", "version": 1})).json()["version"] == 2
            assert db.get(MailboxConnection, org).encrypted_code == stored.encrypted_code
            assert (await owner.put(path, json={"email": "changed@qq.com", "version": 2})).status_code == 422
            assert secret not in (await owner.get(path)).text
            audits = db.scalars(select(AuditEvent).where(AuditEvent.action == "mailbox.configure")).all()
            assert len(audits) == 2
            assert all(secret not in row.before + row.after for row in audits)

    asyncio.run(scenario())


def test_mailbox_generated_key_survives_reopening(tmp_path, monkeypatch):
    from app.consumption import mailbox

    monkeypatch.delenv("MAILBOX_ENCRYPTION_KEY", raising=False)
    monkeypatch.setattr(mailbox.settings, "mailbox_encryption_key", None)
    monkeypatch.setattr(mailbox, "__file__", str(tmp_path / "app" / "consumption" / "mailbox.py"))
    encrypted = mailbox.cipher().encrypt(b"example-code")
    assert (tmp_path / ".mailbox.key").is_file()
    assert mailbox.cipher().decrypt(encrypted) == b"example-code"


def test_mailbox_test_and_schedule_require_admin_and_preserve_secret(context, monkeypatch):
    from cryptography.fernet import Fernet
    from app.consumption import mailbox

    monkeypatch.setenv("MAILBOX_ENCRYPTION_KEY", Fernet.generate_key().decode())
    calls = []
    def probe(address, code):
        calls.append((address, code))
        return "connected"
    monkeypatch.setattr(mailbox, "test_connection", probe)
    application, db = context

    async def scenario():
        async with client(application) as owner, client(application) as member:
            await register(owner)
            org = await organization(owner)
            member_id = await register(member, "mail-schedule@example.test")
            db.add(Membership(organization_id=org, user_id=member_id))
            db.commit()
            path = f"/api/v1/organizations/{org}/mailbox"
            credentials = {"email": "123@qq.com", "authorization_code": "private-test-code", "version": 0}
            assert (await member.post(path + "/test", json=credentials)).status_code == 403
            assert calls == []
            assert (await owner.post(path + "/test", json=credentials)).json()["ok"]
            assert not (await owner.get(path)).json()["configured"]
            invalid = await owner.put(path, json={**credentials, "polling_enabled": True})
            assert invalid.status_code == 422
            saved = await owner.put(path, json={**credentials, "polling_enabled": True, "senders": ["Bank@Example.com"], "cron": "0 0 1 * *", "since": "2026-01-01"})
            assert saved.status_code == 200, saved.text
            assert saved.json()["senders"] == [{"address": "bank@example.com", "note": ""}]
            assert saved.json()["next_run_at"] is not None
            assert saved.json()["cron"] == "0 0 1 * *"
            assert (await owner.post(path + "/test", json={"email": "123@qq.com", "version": 1})).json()["ok"]
            assert calls[-1] == ("123@qq.com", "private-test-code")
            verified = (await owner.get(path)).json()
            assert verified["verification_result"] == "connected"
            assert verified["verified_at"] is not None
            assert "private-test-code" not in str(verified)
            assert (await owner.post(path + "/test", json=credentials)).status_code == 409
            disabled = await owner.put(path, json={"email": "123@qq.com", "version": 1, "polling_enabled": False})
            assert disabled.json()["next_run_at"] is None
            assert disabled.json()["senders"] == [{"address": "bank@example.com", "note": ""}]
            assert (await owner.put(path, json={"email": "123@qq.com", "version": 2, "cron": "not a cron"})).status_code == 422
            stored = db.get(mailbox.MailboxConnection, org)
            stored.encrypted_code = "invalid-ciphertext"
            db.commit()
            fresh = await owner.post(path + "/test", json={"email": "123@qq.com", "version": 2, "authorization_code": "replacement-code"})
            assert fresh.status_code == 200 and fresh.json()["ok"]
            assert calls[-1][1] == "replacement-code"
            assert (await owner.post(path + "/test", json={"email": "123@qq.com", "version": 2})).status_code == 422

    asyncio.run(scenario())


def test_mailbox_polling_is_read_only_filtered_encrypted_and_idempotent(context, monkeypatch):
    from cryptography.fernet import Fernet
    from datetime import timedelta
    from app.consumption import mailbox
    from app.consumption import mailbox_jobs as jobs
    from app.core.database import utc_now

    monkeypatch.setenv("MAILBOX_ENCRYPTION_KEY", Fernet.generate_key().decode())
    application, db = context
    org = None
    async def setup():
        nonlocal org
        async with client(application) as owner:
            await register(owner)
            org = await organization(owner)
            await owner.put(f"/api/v1/organizations/{org}/mailbox", json={"email": "123@qq.com", "authorization_code": "private-test-code", "version": 0, "polling_enabled": True, "senders": ["bank@example.com"], "since": "2026-01-01"})
    asyncio.run(setup())
    options = db.get(jobs.MailboxPolling, org)
    options.next_run_at = utc_now() - timedelta(seconds=1)
    db.commit()
    fetched = []
    class FakeImap:
        def __init__(self, address, context, timeout):
            assert address == "192.0.2.1" and context.check_hostname
            self.sock = self
        def settimeout(self, timeout):
            assert timeout > 0
        def login(self, email, code):
            assert email == "123@qq.com" and code == "private-test-code"
        def select(self, folder, readonly):
            assert folder == "INBOX" and readonly is True
            return "OK", [b"2"]
        def response(self, name):
            assert name == "UIDVALIDITY"
            return name, [b"77"]
        def uid(self, command, *args):
            if command == "search":
                assert args == (None, "SINCE", "01-Jan-2026", "FROM", "bank@example.com")
                return "OK", [b"1 2"]
            uid, fields = args
            if fields == "(RFC822.SIZE)":
                return "OK", [b"1 (RFC822.SIZE 160)"]
            assert fields == "(BODY.PEEK[])"
            fetched.append(uid)
            sender = "bank@example.com" if uid == "1" else "bank@example.com.evil.test"
            return "OK", [(b"BODY[]", f"From: {sender}\r\nSubject: Example statement\r\n\r\nPrivate statement".encode())]
        def logout(self):
            pass
    monkeypatch.setattr(jobs.socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", ("192.0.2.1", 993))])
    monkeypatch.setattr(jobs, "_QQClient", FakeImap)
    factory = lambda: Session(db.bind)
    jobs.poll_one(org, factory)
    db.expire_all()
    messages = db.scalars(select(jobs.MailboxMessage)).all()
    assert len(messages) == 2
    pending = next(row for row in messages if row.status == "unsupported")
    assert "Private statement" not in pending.encrypted_source
    assert b"Private statement" in mailbox.cipher().decrypt(pending.encrypted_source.encode())
    assert next(row for row in messages if row.status == "filtered").encrypted_source == ""
    assert db.scalar(select(jobs.MailboxPolling)).last_imported == 1
    assert db.scalar(select(Consumption)) is None
    options = db.get(jobs.MailboxPolling, org)
    options.next_run_at = utc_now() - timedelta(seconds=1)
    db.commit()
    jobs.poll_one(org, factory)
    db.expire_all()
    assert len(db.scalars(select(jobs.MailboxMessage)).all()) == 2
    assert fetched == ["1", "2"]
    options = db.get(jobs.MailboxPolling, org)
    options.next_run_at = utc_now() - timedelta(seconds=1)
    options.lease_until = utc_now() + timedelta(minutes=5)
    db.commit()
    jobs.poll_one(org, factory)
    assert fetched == ["1", "2"]
    options.enabled = False
    options.lease_until = None
    db.commit()
    jobs.poll_one(org, factory)
    assert fetched == ["1", "2"]
    options.enabled = True
    db.commit()
    def timed_out(*args):
        raise TimeoutError("private server text")
    monkeypatch.setattr(jobs, "open_mailbox", timed_out)
    jobs.poll_one(org, factory)
    db.expire_all()
    options = db.get(jobs.MailboxPolling, org)
    assert options.last_result == "timeout"
    assert options.lease_until is None and options.lease_token is None
    assert options.next_run_at.replace(tzinfo=ZoneInfo("UTC")) > utc_now()
    assert len(db.scalars(select(jobs.MailboxMessage)).all()) == 2


def test_mailbox_connection_errors_do_not_return_server_secrets(monkeypatch):
    import imaplib
    from app.consumption import mailbox_jobs as jobs
    def failed(*args):
        raise imaplib.IMAP4.error("server echoed a private password")
    monkeypatch.setattr(jobs, "open_mailbox", failed)
    assert jobs.test_connection("123@qq.com", "private-code") == "authentication_failed"


def test_mailbox_upgrade_adds_tables_without_replacing_existing_configuration(tmp_path):
    from app.consumption.mailbox import MailboxConnection
    from app.consumption.mailbox_jobs import MailboxPolling, MailboxMessage
    from app.identity.models import Organization

    legacy = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    Organization.__table__.create(legacy)
    MailboxConnection.__table__.create(legacy)
    with legacy.begin() as connection:
        connection.execute(Organization.__table__.insert().values(id="legacy-org", name="Existing ledger"))
        connection.execute(MailboxConnection.__table__.insert().values(
            organization_id="legacy-org", email="existing@qq.com", encrypted_code="unchanged-ciphertext", version=7))
    Base.metadata.create_all(legacy)
    with Session(legacy) as session:
        saved = session.get(MailboxConnection, "legacy-org")
        assert saved.email == "existing@qq.com" and saved.version == 7
        assert saved.encrypted_code == "unchanged-ciphertext"
        assert session.get(MailboxPolling, "legacy-org") is None
        assert session.scalar(select(MailboxMessage)) is None
    legacy.dispose()


def test_cron_uses_organization_timezone_and_crosses_year():
    from datetime import UTC
    from app.consumption.mailbox_jobs import next_run, DEFAULT_CRON
    assert next_run(DEFAULT_CRON, "Asia/Shanghai", datetime(2026, 12, 31, 15, 59, tzinfo=UTC)) == datetime(2026, 12, 31, 16, tzinfo=UTC)
    assert next_run(DEFAULT_CRON, "Asia/Shanghai", datetime(2026, 12, 31, 16, tzinfo=UTC)) == datetime(2027, 1, 31, 16, tzinfo=UTC)


def test_manual_pull_notes_permissions_and_disabled_schedule(context, monkeypatch):
    from app.consumption import mailbox
    from app.consumption import mailbox_jobs as jobs
    from app.core.database import utc_now
    from datetime import timedelta
    application, db = context
    dispatched = []
    monkeypatch.setattr(mailbox, "poll_one", lambda org: dispatched.append(org))

    async def scenario():
        async with client(application) as owner, client(application) as member:
            await register(owner)
            org = await organization(owner)
            member_id = await register(member, "pull-member@example.test")
            db.add(Membership(organization_id=org, user_id=member_id))
            db.commit()
            path = f"/api/v1/organizations/{org}/mailbox"
            credentials = {"email": "123@qq.com", "authorization_code": "private-code", "version": 0}
            for expression in ["* * * * * *", "0 0 31 2 *", "invalid"]:
                assert (await owner.put(path, json={**credentials, "cron": expression})).status_code == 422
            assert (await owner.put(path, json={**credentials, "senders": ["bank@example.com", "Bank@example.com"]})).status_code == 422
            saved = await owner.put(path, json={**credentials, "senders": [{"address": "Bank@Example.com", "note": "CMB statements"}]})
            assert saved.status_code == 200, saved.text
            assert saved.json()["senders"] == [{"address": "bank@example.com", "note": "CMB statements"}]
            assert saved.json()["cron"] == "0 0 1 * *"
            assert saved.json()["polling_enabled"] is False
            assert (await member.post(path + "/pull", json={"version": 1})).status_code == 403
            assert (await owner.post(path + "/pull", json={"version": 9})).status_code == 409
            queued = await owner.post(path + "/pull", json={"version": 1})
            assert queued.status_code == 202 and queued.json()["queued"]
            assert dispatched == [org]
            assert (await owner.post(path + "/pull", json={"version": 1})).status_code == 409
            # Execute the persisted manual request through the real worker with scheduling disabled.
            calls = []
            def offline(*args):
                calls.append(True)
                raise TimeoutError()
            monkeypatch.setattr(jobs, "open_mailbox", offline)
            jobs.poll_one(org, lambda: Session(db.bind))
            db.expire_all()
            status = (await owner.get(path)).json()
            assert calls == [True] and not status["queued"] and not status["running"]
            assert status["last_result"] == "timeout" and status["next_run_at"] is None
            options = db.get(jobs.MailboxPolling, org)
            options.lease_until = utc_now() + timedelta(minutes=5)
            db.commit()
            assert (await owner.post(path + "/pull", json={"version": 1})).status_code == 409
    asyncio.run(scenario())


def test_legacy_interval_migrates_to_monthly_without_touching_credentials(context):
    from app.migrate import migrate_mailbox_schedules
    from app.consumption.mailbox import MailboxConnection
    from app.consumption.mailbox_jobs import MailboxPolling, MailboxSchedule, sender_rules
    application, db = context
    async def setup():
        async with client(application) as owner:
            await register(owner)
            return await organization(owner)
    org = asyncio.run(setup())
    db.add(MailboxConnection(organization_id=org, email="123@qq.com", encrypted_code="unchanged", version=8))
    db.add(MailboxPolling(organization_id=org, enabled=True, interval_minutes=15, since=date(2026, 1, 1), senders_json='["bank@example.com"]'))
    db.commit()
    migrate_mailbox_schedules(db)
    schedule = db.get(MailboxSchedule, org)
    assert schedule.cron == "0 0 1 * *" and not schedule.requested
    options = db.get(MailboxPolling, org)
    assert options.enabled and options.next_run_at.day in (28, 29, 30, 31)
    assert sender_rules(options.senders_json) == [{"address": "bank@example.com", "note": ""}]
    connection = db.get(MailboxConnection, org)
    assert connection.encrypted_code == "unchanged" and connection.version == 8
    schedule.cron = "0 8 * * *"
    db.commit()
    migrate_mailbox_schedules(db)
    assert db.get(MailboxSchedule, org).cron == "0 8 * * *"
