import asyncio
from decimal import Decimal

from app.consumption.models import Consumption
from test_budget_api import add, setup
from test_core_flow import client, context  # noqa: F401


def test_tag_execution_overlap_untagged_months_and_scoped_details(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            url = f"{path}/{budget['id']}"
            for name, color in [("固定开支", "#123456"), ("养车", "#654321")]:
                response = await api.post(f"{url}/tags", json={"version": budget["version"], "name": name, "color": color})
                assert response.status_code == 201
                budget = response.json()
            tag_a = next(tag for tag in budget["tags"] if tag["name"] == "固定开支")
            tag_b = next(tag for tag in budget["tags"] if tag["name"] == "养车")
            budget, both = await add(api, path, budget, "停车费", "100", tag_ids=[tag_a["id"], tag_b["id"]], allocations=[{"month": 1, "amount": "80"}])
            budget, first = await add(api, path, budget, "房租", "50", tag_ids=[tag_a["id"]])
            budget, untagged = await add(api, path, budget, "其他", "25")
            locked = await api.post(f"{url}/lock", json={"version": budget["version"]})
            assert locked.status_code == 200
            budget = locked.json()
            records = path.replace("/budgets", "/consumptions")
            distribution = path.replace("/budgets", "/distribution")
            analysis = path.replace("/budgets", "/analysis")

            async def transaction(amount, target=None, kind="expense", occurred_on="2027-01-01"):
                created = await api.post(records, json={"amount": amount, "kind": kind, "occurred_on": occurred_on})
                assert created.status_code == 201
                fact = created.json()
                if target:
                    assigned = await api.put(distribution, json={"consumption_id": fact["id"], "version": 1, "state": "project", "budget_id": budget["id"], "budget_version": budget["version"], "item_id": target["id"]})
                    assert assigned.status_code == 200, assigned.text
                return fact

            await transaction("20", both)
            await transaction("5", both, "refund")
            await transaction("7", first)
            await transaction("3", untagged)
            await transaction("11")  # Unclassified remains outside tag totals.
            ignored = await transaction("99", both)
            db.get(Consumption, ignored["id"]).status = "ignored"
            db.commit()
            response = await api.get(f"{analysis}/overview", params={"year": 2027, "month": 1})
            assert response.status_code == 200
            overview = response.json()
            assert Decimal(overview["budget"]["planned"]) == 175
            assert Decimal(overview["budget"]["assigned_actual"]) == 25
            groups = {item["id"]: item for item in overview["tag_items"]}
            a, b, none = groups[tag_a["id"]], groups[tag_b["id"]], groups["__untagged__"]
            assert a["item_count"] == 2 and b["item_count"] == 1
            assert Decimal(a["planned"]) == 150 and Decimal(a["actual"]) == 22
            assert Decimal(b["planned"]) == 100 and Decimal(b["actual"]) == 15
            assert Decimal(a["monthly_planned"]) == 80 and Decimal(a["monthly_actual"]) == 22
            assert Decimal(a["monthly_variance"]) == 58
            assert Decimal(none["actual"]) == 3 and none["item_count"] == 1
            details = f"{analysis}/consumptions"
            params = {"year": 2027, "tag_id": tag_a["id"], "month": 1}
            page = await api.get(details, params={**params, "limit": 1})
            assert page.status_code == 200 and page.json()["total"] == 3 and len(page.json()["items"]) == 1
            all_rows = (await api.get(details, params=params)).json()["items"]
            net = sum(Decimal(item["amount"]) * (-1 if item["kind"] == "refund" else 1) for item in all_rows)
            assert net == Decimal(a["monthly_actual"])
            assert (await api.get(details, params={**params, "month": 2})).json()["total"] == 0
            assert (await api.get(details, params={"year": 2027, "tag_id": "__untagged__"})).json()["total"] == 1
            for invalid in [{"item_id": both["id"]}, {"state": "outside"}, {"state": "unclassified"}]:
                assert (await api.get(details, params={**params, **invalid})).status_code == 422
            for invalid in [{"year": 2028}, {"currency": "USD"}, {"tag_id": "foreign-tag"}]:
                assert (await api.get(details, params={**params, **invalid})).status_code == 404
            second_month = (await api.get(f"{analysis}/overview", params={"year": 2027, "month": 2})).json()
            a2 = next(item for item in second_month["tag_items"] if item["id"] == tag_a["id"])
            assert a2["monthly_planned"] is None and Decimal(a2["monthly_actual"]) == 0

    asyncio.run(scenario())
