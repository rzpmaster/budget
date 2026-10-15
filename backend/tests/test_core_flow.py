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
def context():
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
            assert saved.json()["sync_available"] is False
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
