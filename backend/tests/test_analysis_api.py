import asyncio
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.consumption.models import Consumption
from app.core.audit import AuditEvent
from app.identity.models import Membership
from test_budget_api import add, setup
from test_distribution_api import assignment, fixture_data
from test_core_flow import client, context, organization, register  # noqa: F401


def endpoint(data):
    return data["path"].replace("/distribution", "/analysis")


async def create(api, data, amount, kind="expense", occurred_on="2027-08-01", **extra):
    response = await api.post(data["consumptions"], json={
        "amount": amount, "kind": kind, "occurred_on": occurred_on, **extra,
    })
    assert response.status_code == 201, response.text
    return response.json()


async def distribute(api, data, item, state="project", target="child"):
    result = await api.put(data["path"], json=assignment(
        data, state, target, consumption_id=item["id"], version=item["version"],
    ))
    assert result.status_code == 200, result.text
    return result.json()["consumption"]


def test_net_partitions_parent_rollup_pending_and_read_only(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            await distribute(api, data, await create(api, data, "30"))
            await distribute(api, data, await create(api, data, "5", "refund"))
            await distribute(api, data, await create(api, data, "40"), "outside")
            pending = await create(api, data, "999")
            ignored = await create(api, data, "888")
            db.get(Consumption, pending["id"]).status = "pending"
            db.get(Consumption, ignored["id"]).status = "ignored"
            db.commit()
            await create(api, data, "777", currency="USD")
            deleted = await create(api, data, "666")
            assert (await api.delete(f"{data['consumptions']}/{deleted['id']}?version=1")).status_code == 204
            before_audits = len(db.scalars(select(AuditEvent)).all())
            result = await api.get(endpoint(data) + "/overview", params={"year": 2027, "month": 8})
            assert result.status_code == 200, result.text
            overview = result.json()
            totals = overview["annual"]
            assert totals["net"] == "77.3456"
            assert totals["project_net"] == "25.0000"
            assert totals["outside_net"] == "40.0000"
            assert totals["unclassified_net"] == "12.3456"
            assert totals["confirmed_count"] == 4
            assert totals["pending_count"] == 1 and Decimal(totals["pending_net"]) == 999
            assert sum(Decimal(totals[key]) for key in ["project_net", "outside_net", "unclassified_net"]) == Decimal(totals["net"])
            assert Decimal(overview["budget"]["planned"]) == 200
            assert Decimal(overview["budget"]["assigned_actual"]) == 25
            parent = next(item for item in overview["items"] if item["id"] == data["parent"]["id"])
            child = next(item for item in overview["items"] if item["id"] == data["child"]["id"])
            assert Decimal(parent["actual"]) == Decimal(child["actual"]) == 25
            assert overview["selected_month"] == totals
            assert sum(Decimal(row["totals"]["net"]) for row in overview["months"]) == Decimal(totals["net"])
            assert len(db.scalars(select(AuditEvent)).all()) == before_audits
            assert (await api.get(data["budget_path"])).json() == data["budget"]

    asyncio.run(scenario())


def test_monthly_hint_does_not_mark_annual_project_over(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            correction = await api.post(f"{data['budget_path']}/corrections/{data['first']['id']}", json={
                "version": data["budget"]["version"], "confirmed": True, "reason": "月份安排纠错",
                "name": "日常餐饮", "amount": "100", "allocations": [{"month": 8, "amount": "10"}],
            })
            assert correction.status_code == 200
            data["budget"] = correction.json()
            await distribute(api, data, await create(api, data, "20"), target="first")
            response = (await api.get(endpoint(data) + "/overview", params={"year": 2027, "month": 8})).json()
            first = next(item for item in response["items"] if item["id"] == data["first"]["id"])
            assert first["signal"]["code"] == "normal"
            assert first["monthly_signal"]["code"] == "above"
            assert Decimal(first["monthly_variance"]) == -10
            assert first["signal"]["icon"] != first["monthly_signal"]["icon"]
            assert "提示" in first["monthly_signal"]["label"]
            response = (await api.get(endpoint(data) + "/overview", params={"year": 2027, "month": 9})).json()
            first = next(item for item in response["items"] if item["id"] == data["first"]["id"])
            assert first["monthly_planned"] is None and first["monthly_variance"] is None
            assert first["monthly_signal"]["code"] == "unplanned"
            assert first["signal"]["code"] == "normal"

    asyncio.run(scenario())


def test_annual_status_thresholds_use_exact_amounts_before_rounding(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            item = await distribute(api, data, data["consumption"], target="first")
            url = f"{data['consumptions']}/{item['id']}"
            for amount, code in [("79.9999", "normal"), ("80", "warning"),
                                 ("100", "warning"), ("100.0001", "over")]:
                changed = await api.put(url, json={"version": item["version"], "amount": amount,
                                                   "occurred_on": "2027-08-01"})
                assert changed.status_code == 200
                item = changed.json()
                response = (await api.get(endpoint(data) + "/overview", params={"year": 2027})).json()
                first = next(row for row in response["items"] if row["id"] == data["first"]["id"])
                assert first["signal"]["code"] == code
                assert Decimal(first["remaining"]) == 100 - Decimal(amount)
            assert first["usage_percent"] == "100.0" and first["signal"]["code"] == "over"

    asyncio.run(scenario())


def test_no_budget_draft_and_currency_scoping(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            budget, item = await add(api, path, budget, amount=None)
            analysis = path.replace("/budgets", "/analysis/overview")
            consumptions = path.replace("/budgets", "/consumptions")
            for currency, amount in [("CNY", "10"), ("USD", "20")]:
                await api.post(consumptions, json={"amount": amount, "currency": currency,
                                                    "occurred_on": "2027-01-01"})
            result = (await api.get(analysis, params={"year": 2027, "month": 1})).json()
            assert result["annual"]["net"] == "10.0000"
            assert result["budget"]["status"] == "draft"
            assert result["budget"]["assigned_actual"] is None and result["budget"]["signal"]["code"] == "draft"
            assert result["items"][0]["actual"] is None and result["items"][0]["remaining"] is None
            result = (await api.get(analysis, params={"year": 2027, "currency": "USD"})).json()
            assert result["budget"] is None and result["items"] == []
            assert Decimal(result["annual"]["net"]) == 20
            result = (await api.get(analysis, params={"year": 2026})).json()
            assert result["budget"] is None and Decimal(result["annual"]["net"]) == 0
            assert len(result["months"]) == 12
            assert (await api.get(analysis, params={"year": 2027, "month": 13})).status_code == 422

    asyncio.run(scenario())


def test_drilldown_parent_children_matches_totals_and_excludes_unconfirmed(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            await distribute(api, data, await create(api, data, "20"))
            await distribute(api, data, await create(api, data, "5", "refund"))
            await distribute(api, data, await create(api, data, "40", occurred_on="2027-09-01"))
            await distribute(api, data, await create(api, data, "7"), "outside")
            pending = await create(api, data, "999")
            db.get(Consumption, pending["id"]).status = "pending"
            db.commit()
            url = endpoint(data) + "/consumptions"
            params = {"year": 2027, "month": 8, "item_id": data["parent"]["id"]}
            page = (await api.get(url, params=params)).json()
            assert page["total"] == 2
            net = sum(Decimal(row["amount"]) * (-1 if row["kind"] == "refund" else 1) for row in page["items"])
            assert net == 15
            result = (await api.get(endpoint(data) + "/overview", params={"year": 2027, "month": 8})).json()
            parent = next(item for item in result["items"] if item["id"] == data["parent"]["id"])
            assert Decimal(parent["monthly_actual"]) == net
            assert len((await api.get(url, params={**params, "limit": 1})).json()["items"]) == 1
            assert (await api.get(url, params={"year": 2027, "state": "outside"})).json()["total"] == 1
            assert (await api.get(url, params={"year": 2027, "state": "unclassified"})).json()["total"] == 1
            assert (await api.get(url, params={**params, "state": "outside"})).status_code == 422

    asyncio.run(scenario())


def test_reassignment_deletion_and_restoration_recompute_without_cache(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            item = await distribute(api, data, data["consumption"], target="first")
            overview = endpoint(data) + "/overview"
            initial = (await api.get(overview, params={"year": 2027})).json()
            changed = await api.put(data["path"], json=assignment(data, target="child", version=item["version"]))
            assert changed.status_code == 200
            item = changed.json()["consumption"]
            result = (await api.get(overview, params={"year": 2027})).json()
            assert result["annual"] == initial["annual"]
            first = next(row for row in result["items"] if row["id"] == data["first"]["id"])
            assert Decimal(first["actual"]) == 0
            url = f"{data['consumptions']}/{item['id']}"
            assert (await api.delete(f"{url}?version={item['version']}")).status_code == 204
            result = (await api.get(overview, params={"year": 2027})).json()
            assert Decimal(result["annual"]["net"]) == 0
            assert (await api.post(f"{url}/restore?version={item['version'] + 1}")).status_code == 200
            result = (await api.get(overview, params={"year": 2027})).json()
            assert result["annual"] == initial["annual"]

    asyncio.run(scenario())


def test_backdated_refund_uses_accounting_month_without_changing_actual_date(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            data = await fixture_data(api)
            refund = await create(api, data, "5", "refund", occurred_on="2028-02-01")
            # The refund-period selection API is a separate upcoming consumption feature.
            fact = db.get(Consumption, refund["id"])
            fact.accounting_on = date(2027, 8, 1)
            db.commit()
            await distribute(api, data, refund)
            result = (await api.get(endpoint(data) + "/overview", params={"year": 2027, "month": 8})).json()
            assert Decimal(result["selected_month"]["project_net"]) == -5
            assert Decimal(result["months"][7]["totals"]["refunds"]) == 5
            result = (await api.get(endpoint(data) + "/overview", params={"year": 2028, "month": 2})).json()
            assert Decimal(result["annual"]["net"]) == 0
            details = (await api.get(endpoint(data) + "/consumptions", params={"year": 2027, "state": "project"})).json()
            assert details["items"][0]["occurred_on"] == "2028-02-01"

    asyncio.run(scenario())


def test_analysis_permissions_and_foreign_item_ids(context):
    application, db = context

    async def scenario():
        async with client(application) as owner, client(application) as member:
            data = await fixture_data(owner)
            member_id = await register(member, "member@example.test")
            org = data["path"].split("/")[-2]
            url = endpoint(data)
            assert (await member.get(url + "/overview", params={"year": 2027})).status_code == 403
            db.add(Membership(organization_id=org, user_id=member_id))
            db.commit()
            assert (await member.get(url + "/overview", params={"year": 2027})).status_code == 200
            other = await organization(owner, "其他组织")
            foreign_url = url.replace(org, other) + "/consumptions"
            assert (await owner.get(foreign_url, params={"year": 2027, "item_id": data["first"]["id"]})).status_code == 404
            assert (await member.get(foreign_url, params={"year": 2027})).status_code == 403
            assert (await owner.post(url + "/overview", json={"year": 2027})).status_code == 405

    asyncio.run(scenario())
