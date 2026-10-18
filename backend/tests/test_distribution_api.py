import asyncio

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditEvent
from app.core.database import Base, get_db, make_engine
from app.distribution.models import Distribution
from app.consumption.models import Consumption
from app.identity.models import Membership
from app.main import create_app
from test_budget_api import add, setup
from test_core_flow import client, context, organization, register  # noqa: F401


async def fixture_data(api):
    path, budget = await setup(api)
    budget, first = await add(api, path, budget, "日常餐饮", "100")
    tagged = await api.post(f"{path}/{budget['id']}/tags", json={"version": budget["version"], "name": "旅行", "color": "#416d5c"})
    assert tagged.status_code == 201
    budget = tagged.json()
    parent = budget["tags"][0]
    budget, child = await add(api, path, budget, "旅行餐饮", "100", tag_ids=[parent["id"]])
    url = f"{path}/{budget['id']}"
    locked = await api.post(f"{url}/lock", json={"version": budget["version"]})
    assert locked.status_code == 200, locked.text
    consumption_path = path.replace("/budgets", "/consumptions")
    item = await api.post(consumption_path, json={"amount": "12.3456", "occurred_on": "2027-08-01"})
    assert item.status_code == 201
    return {
        "path": path.replace("/budgets", "/distribution"), "consumptions": consumption_path,
        "budget_path": url, "budget": locked.json(), "first": first, "parent": parent,
        "child": child, "consumption": item.json(),
    }


def assignment(data, state="project", target="first", **overrides):
    result = {"consumption_id": data["consumption"]["id"],
              "version": data["consumption"]["version"], "state": state}
    if state != "unclassified":
        result.update(budget_id=data["budget"]["id"], budget_version=data["budget"]["version"])
    if state == "project":
        result["item_id"] = data[target]["id"]
    return {**result, **overrides}


def test_manual_reassignment_outside_and_clear_preserve_facts_and_budget(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            queue = (await api.get(data["path"])).json()
            assert queue["total"] == 1 and queue["items"][0]["state"] == "unclassified"
            for version, state, target in [(1, "project", "first"), (2, "project", "child"),
                                            (3, "outside", "first"), (4, "unclassified", "first")]:
                response = await api.put(data["path"], json=assignment(
                    data, state, target, version=version,
                ))
                assert response.status_code == 200, response.text
                result = response.json()
                assert result["state"] == state
                assert result["consumption"]["version"] == version + 1
                for field in ["amount", "currency", "occurred_on", "accounting_on", "merchant"]:
                    assert result["consumption"][field] == data["consumption"][field]
            assert (await api.get(data["budget_path"])).json() == data["budget"]
            assert len((await api.get(data["consumptions"])).json()) == 1
            assert db.get(Distribution, data["consumption"]["id"]) is None
            audits = db.scalars(select(AuditEvent).where(AuditEvent.action == "distribution.assign")).all()
            assert len(audits) == 4

    asyncio.run(scenario())


def test_draft_wrong_year_currency_tag_target_and_stale_budget_rejected(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            assert (await api.put(data["path"], json=assignment(data, target="parent"))).status_code == 404
            assert (await api.put(data["path"], json=assignment(data, budget_version=1))).status_code == 409
            assert (await api.put(data["path"], json=assignment(data, item_id="missing"))).status_code == 404
            budgets_path = data["budget_path"].rsplit("/", 1)[0]
            draft = (await api.post(budgets_path, json={"year": 2028, "name": "下一年"})).json()
            assert (await api.put(data["path"], json=assignment(
                data, "outside", budget_id=draft["id"], budget_version=1,
            ))).status_code == 409
            original = db.get(Consumption, data["consumption"]["id"])
            original.currency = "USD"
            db.commit()
            assert (await api.put(data["path"], json=assignment(data))).status_code == 422
            original.currency, original.accounting_on = "CNY", original.accounting_on.replace(year=2026)
            db.commit()
            assert (await api.put(data["path"], json=assignment(data))).status_code == 422
            assert (await api.put(data["path"], json=assignment(data, "outside"))).status_code == 422
            db.refresh(original)
            assert original.version == 1
            assert not db.scalars(select(Distribution)).all()

    asyncio.run(scenario())


def test_inactive_or_unconfirmed_consumptions_do_not_enter_projects(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            item = db.get(Consumption, data["consumption"]["id"])
            for status in ["pending", "ignored"]:
                item.status = status
                db.commit()
                assert (await api.put(data["path"], json=assignment(data))).status_code == 422
                assert (await api.get(data["path"])).json()["total"] == 0
            item.status = "confirmed"
            db.commit()
            correction = await api.post(f"{data['budget_path']}/corrections/{data['child']['id']}", json={
                "version": data["budget"]["version"], "name": "旅行餐饮", "amount": "100",
                "active": False, "reason": "停止使用", "confirmed": True,
            })
            assert correction.status_code == 200
            assert (await api.put(data["path"], json=assignment(
                data, target="child", budget_version=correction.json()["version"],
            ))).status_code == 422
            assert db.get(Consumption, item.id).version == 1

    asyncio.run(scenario())


def test_permission_defaults_and_cross_organization_targets(context):
    application, db = context

    async def scenario():
        async with client(application) as owner, client(application) as member:
            data = await fixture_data(owner)
            member_id = await register(member, "member@example.test")
            org = data["path"].split("/")[-2]
            db.add(Membership(user_id=member_id, organization_id=org))
            db.commit()
            assert (await member.get(data["path"])).status_code == 200
            assert (await member.put(data["path"], json=assignment(data))).status_code == 403
            access = f"/api/v1/organizations/{org}/members/{member_id}/consumption-access"
            assert (await owner.put(access, json={"consumption_access": "edit"})).status_code == 200
            assert (await member.put(data["path"], json=assignment(data))).status_code == 200
            second = await organization(owner, "其他组织")
            foreign_path = data["path"].replace(org, second)
            assert (await owner.put(foreign_path, json=assignment(data, version=2))).status_code == 404
            foreign_budget = (await owner.post(f"/api/v1/organizations/{second}/budgets", json={
                "year": 2027, "name": "其他组织预算",
            })).json()
            assert (await owner.put(data["path"], json=assignment(
                data, version=2, budget_id=foreign_budget["id"], budget_version=1,
            ))).status_code == 404
            assert (await owner.put(access, json={"consumption_access": "read_only"})).status_code == 200
            assert (await member.put(data["path"], json=assignment(data, "unclassified", version=2))).status_code == 403

    asyncio.run(scenario())


def test_batch_is_atomic_and_versions_are_shared_with_consumption_edit(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            second = (await api.post(data["consumptions"], json={
                "amount": "20", "occurred_on": "2027-09-01",
            })).json()
            requests = [assignment(data), assignment(data, consumption_id=second["id"], item_id="missing")]
            assert (await api.post(f"{data['path']}/batch", json={"assignments": requests})).status_code == 404
            for item in (await api.get(data["consumptions"])).json():
                assert item["version"] == 1
            assert len(db.scalars(select(Distribution)).all()) == 0
            requests[1]["item_id"] = data["child"]["id"]
            response = await api.post(f"{data['path']}/batch", json={"assignments": requests})
            assert response.status_code == 200, response.text
            assert [row["consumption"]["id"] for row in response.json()] == [data["consumption"]["id"], second["id"]]
            assert (await api.put(data["path"], json=assignment(data))).status_code == 409
            assert (await api.put(f"{data['consumptions']}/{second['id']}", json={
                "version": 1, "amount": "99", "occurred_on": "2027-09-01",
            })).status_code == 409
            assert (await api.post(f"{data['path']}/batch", json={
                "assignments": [assignment(data, version=2), assignment(data, version=2)],
            })).status_code == 422
            assert len(db.scalars(select(AuditEvent).where(AuditEvent.action == "distribution.assign")).all()) == 2

    asyncio.run(scenario())


def test_consumption_edits_invalidate_only_incompatible_links_and_restore_is_safe(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            assigned = await api.put(data["path"], json=assignment(data))
            assert assigned.status_code == 200
            url = f"{data['consumptions']}/{data['consumption']['id']}"
            changed = await api.put(url, json={
                "version": 2, "amount": "25", "occurred_on": "2027-10-01", "merchant": "修正说明",
            })
            assert changed.status_code == 200
            assert (await api.get(data["path"])).json()["items"][0]["state"] == "project"
            assert (await api.delete(f"{url}?version=3")).status_code == 204
            assert (await api.get(data["path"])).json()["total"] == 0
            assert db.get(Distribution, data["consumption"]["id"]) is not None
            assert (await api.post(f"{url}/restore?version=4")).status_code == 200
            assert (await api.get(data["path"])).json()["items"][0]["state"] == "project"
            assert (await api.put(url, json={
                "version": 5, "amount": "25", "occurred_on": "2028-01-01",
            })).status_code == 200
            assert (await api.get(data["path"])).json()["items"][0]["state"] == "unclassified"
            assert len(db.scalars(select(AuditEvent).where(AuditEvent.action == "distribution.invalidate")).all()) == 1
            assert (await api.put(url, json={
                "version": 6, "amount": "25", "occurred_on": "2027-01-01",
            })).status_code == 200
            assert (await api.put(data["path"], json=assignment(data, version=7))).status_code == 200
            assert (await api.put(url, json={
                "version": 8, "amount": "25", "currency": "USD", "occurred_on": "2027-01-01",
            })).status_code == 200
            assert (await api.get(data["path"])).json()["items"][0]["state"] == "unclassified"

    asyncio.run(scenario())


def test_queue_filters_pagination_and_assignment_input_validation(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            assert (await api.put(data["path"], json=assignment(data, "outside"))).status_code == 200
            await api.post(data["consumptions"], json={"amount": "10", "occurred_on": "2028-01-01"})
            result = await api.get(data["path"], params={"year": 2027, "state": "outside", "currency": "CNY"})
            assert result.status_code == 200 and result.json()["total"] == 1
            assert (await api.get(data["path"], params={"state": "project"})).json()["total"] == 0
            assert (await api.get(data["path"], params={"state": "unclassified"})).json()["total"] == 1
            page = (await api.get(data["path"], params={"limit": 1, "offset": 1})).json()
            assert page["total"] == 2 and len(page["items"]) == 1
            for invalid in [{"state": "project", "item_id": None},
                            {"state": "outside", "item_id": data["first"]["id"]},
                            {"state": "unclassified", "budget_id": data["budget"]["id"]}]:
                assert (await api.put(data["path"], json=assignment(data, **invalid))).status_code == 422

    asyncio.run(scenario())


def test_concurrent_assignment_and_consumption_edit_have_one_winner(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'distribution.db').as_posix()}")
    Base.metadata.create_all(engine)
    application = create_app()

    def database():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    application.dependency_overrides[get_db] = database

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            responses = await asyncio.gather(
                api.put(data["path"], json=assignment(data)),
                api.put(f"{data['consumptions']}/{data['consumption']['id']}", json={
                    "version": 1, "amount": "25", "occurred_on": "2027-08-01",
                }),
            )
            assert sorted(response.status_code for response in responses) == [200, 409]
            fact = (await api.get(data["consumptions"])).json()[0]
            assert fact["version"] == 2
            queue = (await api.get(data["path"])).json()
            assert queue["total"] == 1
            if responses[0].status_code == 200:
                assert queue["items"][0]["state"] == "project"
                assert fact["amount"] == data["consumption"]["amount"]
            else:
                assert queue["items"][0]["state"] == "unclassified"

    try:
        asyncio.run(scenario())
    finally:
        engine.dispose()
