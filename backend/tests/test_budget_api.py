import asyncio
import json
from decimal import Decimal

from sqlalchemy import select

from app.core.audit import AuditEvent
from app.core.database import Base, get_db, make_engine
from app.identity.models import Membership
from app.main import create_app
from sqlalchemy.orm import Session
from test_core_flow import client, context, organization, register  # noqa: F401


async def setup(api, currency="CNY"):
    await register(api)
    org = await organization(api)
    path = f"/api/v1/organizations/{org}/budgets"
    response = await api.post(path, json={"year": 2027, "name": "年度预算", "currency": currency})
    assert response.status_code == 201, response.text
    return path, response.json()


async def add(api, path, budget, name="餐饮", amount="1200", parent=None, **extra):
    suffix = f"/items/{parent}/children" if parent else "/items"
    response = await api.post(f"{path}/{budget['id']}{suffix}", json={
        "name": name, "amount": amount, "version": budget["version"], **extra,
    })
    assert response.status_code == 201, response.text
    result = response.json()
    return result, next(item for item in result["items"] if item["name"] == name)


def test_lock_requires_positive_known_amounts_and_rolls_back(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            url = f"{path}/{budget['id']}"
            assert (await api.post(f"{url}/lock", json={"version": 1})).status_code == 422
            assert (await api.get(url)).json()["version"] == 1
            budget, root = await add(api, path, budget, amount=None)
            assert budget["total"] is None and root["amount"] is None
            before = len(db.scalars(select(AuditEvent)).all())
            assert (await api.post(f"{url}/lock", json={"version": 2})).status_code == 422
            assert len(db.scalars(select(AuditEvent)).all()) == before
            changed = await api.put(f"{url}/items/{root['id']}", json={
                "version": 2, "name": root["name"], "amount": "0",
            })
            assert changed.status_code == 200
            assert Decimal(changed.json()["items"][0]["amount"]) == 0
            assert (await api.post(f"{url}/lock", json={"version": 3})).status_code == 422
            assert (await api.get(url)).json()["status"] == "draft"

    asyncio.run(scenario())


def test_parent_totals_two_levels_and_months_migration(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            budget, root = await add(api, path, budget, "旅行", "100", allocations=[
                {"month": 8, "amount": "100"},
            ])
            url = f"{path}/{budget['id']}"
            request = {"version": 2, "name": "住宿", "amount": "100"}
            assert (await api.post(f"{url}/items/{root['id']}/children", json=request)).status_code == 422
            response = await api.post(f"{url}/items/{root['id']}/children?inherit_allocations=true",
                                      json=request)
            assert response.status_code == 201, response.text
            budget = response.json()
            parent = next(item for item in budget["items"] if item["id"] == root["id"])
            child = next(item for item in budget["items"] if item["parent_id"] == root["id"])
            assert parent["allocations"] == []
            assert child["allocations"][0]["month"] == 8
            assert Decimal(budget["total"]) == 100
            extra = {"version": 3, "name": "交通", "amount": "1"}
            assert (await api.post(f"{url}/items/{root['id']}/children", json=extra)).status_code == 422
            assert (await api.post(f"{url}/items/{child['id']}/children", json=extra)).status_code == 422
            lowered = await api.put(f"{url}/items/{root['id']}", json={
                "version": 3, "name": "旅行", "amount": "99",
            })
            assert lowered.status_code == 422
            locked = await api.post(f"{url}/lock", json={"version": 3})
            assert locked.status_code == 200 and locked.json()["status"] == "locked"

    asyncio.run(scenario())


def test_auto_sum_zero_cap_and_duplicate_names(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            budget, root = await add(api, path, budget, "旅行", None)
            budget, child = await add(api, path, budget, "住宿", "100", root["id"])
            url = f"{path}/{budget['id']}"
            assert Decimal(budget["total"]) == 100
            assert next(item for item in budget["items"] if item["id"] == root["id"])["amount"] is None
            duplicate = {"version": 3, "name": "住宿", "amount": "50"}
            assert (await api.post(f"{url}/items/{root['id']}/children", json=duplicate)).status_code == 422
            budget, other = await add(api, path, budget, "日常", "100")
            budget, _ = await add(api, path, budget, "住宿", "30", other["id"])
            budget, zero = await add(api, path, budget, "待定", "0")
            assert (await api.post(f"{url}/items/{zero['id']}/children", json={
                "version": budget["version"], "name": "交通", "amount": "1",
            })).status_code == 422
            deleted = await api.post(f"{url}/items/{zero['id']}/delete",
                                     json={"version": budget["version"]})
            assert deleted.status_code == 200
            locked = await api.post(f"{url}/lock", json={"version": deleted.json()["version"]})
            assert locked.status_code == 200, locked.text

    asyncio.run(scenario())


def test_monthly_presets_tail_cents_and_duplicate_month_rollback(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            budget, item = await add(api, path, budget, amount="100")
            url = f"{path}/{budget['id']}/items/{item['id']}"
            response = await api.post(f"{url}/allocation-preset", json={"version": 2, "mode": "even"})
            assert response.status_code == 200, response.text
            months = response.json()["items"][0]["allocations"]
            assert sum((Decimal(row["amount"]) for row in months), Decimal(0)) == Decimal("100")
            assert max(Decimal(row["amount"]) for row in months) - min(
                Decimal(row["amount"]) for row in months) == Decimal("0.01")
            duplicated = [{"month": 1, "amount": "1"}, {"month": 1, "amount": "2"}]
            assert (await api.put(f"{url}/allocations", json={
                "version": 3, "allocations": duplicated,
            })).status_code == 422
            assert (await api.put(f"{url}/allocations", json={
                "version": 3, "allocations": [{"month": 1, "amount": "101"}],
            })).status_code == 422
            response = await api.post(f"{url}/allocation-preset", json={
                "version": 3, "mode": "all", "month": 8,
            })
            assert response.status_code == 200
            assert response.json()["items"][0]["allocations"] == [{"month": 8, "amount": "100.0000"}]
            response = await api.post(f"{url}/allocation-preset", json={
                "version": 4, "mode": "monthly", "monthly_amount": "2000",
            })
            assert response.status_code == 200
            assert Decimal(response.json()["total"]) == 24000
            assert len(response.json()["items"][0]["allocations"]) == 12
            renamed = await api.put(url, json={
                "version": 5, "name": "年度餐饮", "amount": "24000",
            })
            assert renamed.status_code == 200
            assert len(renamed.json()["items"][0]["allocations"]) == 12
            assert (await api.put(url, json={
                "version": 6, "name": "年度餐饮", "amount": "100",
            })).status_code == 422

    asyncio.run(scenario())


def test_locked_budget_rejects_all_normal_mutations_and_requires_audited_correction(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            budget, item = await add(api, path, budget)
            url = f"{path}/{budget['id']}"
            locked = (await api.post(f"{url}/lock", json={"version": 2})).json()
            original_time = locked["locked_at"]
            operations = [
                ("post", "/items", {"version": 3, "name": "新项目", "amount": "10"}),
                ("post", f"/items/{item['id']}/children", {"version": 3, "name": "子项目"}),
                ("put", f"/items/{item['id']}", {"version": 3, "name": "改名", "amount": "10"}),
                ("put", f"/items/{item['id']}/allocations", {"version": 3, "allocations": []}),
                ("post", f"/items/{item['id']}/delete", {"version": 3}),
                ("post", f"/items/{item['id']}/allocation-preset", {"version": 3, "mode": "even"}),
                ("put", "/order", {"version": 3, "groups": [{"item_ids": [item["id"]]}]}),
                ("put", "", {"version": 3, "year": 2027, "name": "改名"}),
            ]
            for method, suffix, payload in operations:
                assert (await api.request(method, url + suffix, json=payload)).status_code == 409
            correction = {"version": 3, "name": item["name"], "amount": "1300",
                          "reason": "录入错误更正", "confirmed": True}
            bad = {**correction, "reason": "  "}
            assert (await api.post(f"{url}/corrections/{item['id']}", json=bad)).status_code == 422
            assert (await api.post(f"{url}/corrections/{item['id']}", json={
                **correction, "confirmed": False,
            })).status_code == 422
            assert (await api.post(f"{url}/corrections/{item['id']}", json={
                **correction, "amount": "0",
            })).status_code == 422
            response = await api.post(f"{url}/corrections/{item['id']}", json=correction)
            assert response.status_code == 200, response.text
            assert response.json()["status"] == "locked" and response.json()["locked_at"] == original_time
            assert Decimal(response.json()["total"]) == 1300
            events = db.scalars(select(AuditEvent).where(AuditEvent.action == "budget.correction")).all()
            assert len(events) == 1
            audit = json.loads(events[0].after)
            assert audit["reason"] == "录入错误更正"
            assert Decimal(json.loads(events[0].before)["total"]) == 1200
            consumption_path = path.replace("/budgets", "/consumptions")
            assert (await api.post(consumption_path, json={"amount": "5"})).status_code == 201

    asyncio.run(scenario())


def test_copy_preserves_structure_is_independent_and_does_not_modify_locked_source(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            budget, root = await add(api, path, budget, "旅行", None)
            budget, child = await add(api, path, budget, "住宿", "100", root["id"],
                                      allocations=[{"month": 8, "amount": "100"}])
            url = f"{path}/{budget['id']}"
            source = (await api.post(f"{url}/lock", json={"version": 3})).json()
            copied = await api.post(f"{url}/copy", json={
                "source_version": source["version"], "year": 2028, "name": "下一年",
            })
            assert copied.status_code == 201, copied.text
            target = copied.json()
            assert target["status"] == "draft" and target["version"] == 1
            assert target["items"][0]["id"] not in {item["id"] for item in source["items"]}
            assert next(item for item in target["items"] if item["name"] == "住宿")["allocations"]
            assert (await api.get(url)).json() == source
            duplicate = await api.post(path, json={"year": 2028, "name": "重复"})
            assert duplicate.status_code == 409
            assert (await api.post(f"{url}/copy", json={
                "source_version": source["version"], "year": 2029, "name": "币种变更", "currency": "USD",
            })).status_code == 422
            assert len((await api.get(path)).json()) == 2
            target_child = next(item for item in target["items"] if item["name"] == "住宿")
            changed = await api.put(f"{path}/{target['id']}/items/{target_child['id']}", json={
                "version": 1, "name": "住宿", "amount": "200",
            })
            assert changed.status_code == 200 and Decimal(changed.json()["total"]) == 200
            assert (await api.get(url)).json() == source

    asyncio.run(scenario())


def test_reorder_cross_group_cap_and_stale_version(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            budget, first = await add(api, path, budget, "旅行", None)
            budget, child = await add(api, path, budget, "住宿", "100", first["id"])
            budget, second = await add(api, path, budget, "日常", "50")
            url = f"{path}/{budget['id']}"
            payload = {"version": 4, "groups": [
                {"parent_id": first["id"], "item_ids": []},
                {"parent_id": second["id"], "item_ids": [child["id"]]},
            ]}
            assert (await api.put(f"{url}/order", json=payload)).status_code == 422
            assert (await api.get(url)).json() == budget
            updated = await api.put(f"{url}/items/{second['id']}", json={
                "version": 4, "name": "日常", "amount": "100",
            })
            assert updated.status_code == 200
            assert (await api.put(f"{url}/order", json=payload)).status_code == 409
            moved = await api.put(f"{url}/order", json={**payload, "version": 5})
            assert moved.status_code == 200, moved.text
            assert next(row for row in moved.json()["items"] if row["id"] == child["id"])["parent_id"] == second["id"]
            deleted = await api.post(f"{url}/items/{second['id']}/delete", json={"version": 6})
            assert deleted.status_code == 200
            assert {row["id"] for row in deleted.json()["items"]} == {first["id"]}

    asyncio.run(scenario())


def test_members_cannot_write_and_foreign_budget_ids_are_hidden(context):
    application, db = context

    async def scenario():
        async with client(application) as owner, client(application) as member:
            path, budget = await setup(owner)
            org = path.split("/")[-2]
            member_id = await register(member, "member@example.test")
            db.add(Membership(organization_id=org, user_id=member_id, consumption_access="edit"))
            db.commit()
            assert (await member.get(path)).status_code == 200
            assert (await member.post(path, json={"year": 2028, "name": "无权限"})).status_code == 403
            assert (await member.post(f"{path}/{budget['id']}/lock", json={"version": 1})).status_code == 403
            assert (await member.post(f"{path}/{budget['id']}/items", json={
                "version": 1, "name": "无权限",
            })).status_code == 403
            other_org = await organization(owner, "其他组织")
            other_path = f"/api/v1/organizations/{other_org}/budgets/{budget['id']}"
            assert (await owner.get(other_path)).status_code == 404
            assert (await owner.post(f"{other_path}/items", json={
                "version": 1, "name": "跨组织",
            })).status_code == 404
            assert (await member.get(other_path)).status_code == 403

    asyncio.run(scenario())


def test_jpy_presets_use_whole_yen_and_invalid_inputs_do_not_mutate(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api, "JPY")
            url = f"{path}/{budget['id']}"
            for invalid in [{"amount": "0.01"}, {"amount": "1", "name": "  "},
                            {"amount": "1", "parent_id": "fake"}]:
                result = await api.post(f"{url}/items", json={
                    "version": 1, "name": "项目", **invalid,
                })
                assert result.status_code == 422
            assert (await api.get(url)).json()["version"] == 1
            budget, item = await add(api, path, budget, amount="100")
            result = await api.post(f"{url}/items/{item['id']}/allocation-preset", json={
                "version": 2, "mode": "even",
            })
            assert result.status_code == 200
            amounts = [Decimal(row["amount"]) for row in result.json()["items"][0]["allocations"]]
            assert sum(amounts) == 100 and set(amounts) == {Decimal(8), Decimal(9)}
            copied = await api.post(f"{url}/copy", json={
                "source_version": 3, "year": 2028, "name": "下一年日元预算",
            })
            assert copied.status_code == 201 and copied.json()["currency"] == "JPY"

    asyncio.run(scenario())


def test_concurrent_child_creation_serializes_budget_capacity(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'concurrency.db').as_posix()}")
    Base.metadata.create_all(engine)
    application = create_app()

    def database():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    application.dependency_overrides[get_db] = database

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            budget, root = await add(api, path, budget, "旅行", "100")
            url = f"{path}/{budget['id']}"
            results = await asyncio.gather(*[
                api.post(f"{url}/items/{root['id']}/children", json={
                    "version": budget["version"], "name": name, "amount": "60",
                }) for name in ["住宿", "交通"]
            ])
            assert sorted(response.status_code for response in results) == [201, 409]
            current = (await api.get(url)).json()
            assert current["version"] == 3
            children = [item for item in current["items"] if item["parent_id"] == root["id"]]
            assert len(children) == 1 and Decimal(children[0]["amount"]) == 60
            with Session(engine) as db:
                events = db.scalars(select(AuditEvent).where(
                    AuditEvent.action == "budget.child.create",
                )).all()
                assert len(events) == 1

    try:
        asyncio.run(scenario())
    finally:
        engine.dispose()
