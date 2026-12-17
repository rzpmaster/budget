import asyncio
from decimal import Decimal

from app.consumption.models import Consumption
from app.consumption.refunds import RefundLink
from test_core_flow import client, context  # noqa: F401
from test_expense_classification import fixture, expense


def test_execution_tag_ranking_refunds_months_and_sorted_pagination(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            path, base, budget, tags, life, _ = await fixture(api)
            extra = await api.post(base + "/tags", json={"name": "其他", "color": "#123456"})
            assert extra.status_code == 201
            tags["其他"] = extra.json()

            async def record(amount, names=(), month=3, state="project", kind="expense"):
                fact = await expense(api, path, "Test", amount=amount, occurred_on=f"2027-{month:02d}-01", kind=kind)
                if names:
                    labeled = await api.put(base + "/labels", json={"items": [{"consumption_id": fact["id"], "version": 1, "tag_ids": [tags[name]["id"] for name in names]}]})
                    assert labeled.status_code == 200, labeled.text
                version = 2 if names else 1
                if state:
                    response = await api.put(base, json={"consumption_id": fact["id"], "version": version, "state": state, "budget_id": budget["id"], "budget_version": budget["version"], **({"item_id": life["id"]} if state == "project" else {})})
                    assert response.status_code == 200, response.text
                return fact

            original = await record("100", ["餐饮", "住宿"])
            await record("60", ["出行"])
            await record("40", ["住宿"])
            await record("20", ["其他"])
            await record("90", ["餐饮"], month=4)
            refund = await record("30", kind="refund")
            org = db.get(Consumption, original["id"]).organization_id
            db.add(RefundLink(refund_id=refund["id"], original_id=original["id"], organization_id=org))
            db.commit()
            await record("80", state="outside")
            await record("25", state=None)
            ignored = await record("500", ["其他"])
            db.get(Consumption, ignored["id"]).status = "ignored"
            db.commit()
            analysis = base.replace("/distribution", "/analysis")
            response = await api.get(analysis + "/overview", params={"year": 2027, "month": 3})
            assert response.status_code == 200, response.text
            data = response.json()
            item = next(row for row in data["items"] if row["id"] == life["id"])
            assert [(tag["name"], Decimal(tag["amount"])) for tag in item["expense_tags"]] == [("餐饮", Decimal(160)), ("住宿", Decimal(110)), ("出行", Decimal(60)), ("其他", Decimal(20))]
            assert [(tag["name"], Decimal(tag["amount"])) for tag in item["monthly_expense_tags"]] == [("住宿", Decimal(110)), ("餐饮", Decimal(70)), ("出行", Decimal(60)), ("其他", Decimal(20))]
            assert item["expense_tags"][0]["count"] == 2
            assert data["tag_items"][0]["expense_tags"] == item["expense_tags"]
            assert Decimal(data["annual"]["project_net"]) == 280
            assert Decimal(data["annual"]["outside_net"]) == 80
            assert Decimal(data["annual"]["unclassified_net"]) == 25
            assert Decimal(data["annual"]["net"]) == 385
            params = {"year": 2027, "item_id": life["id"], "sort_by": "expense_tag", "group_refunds": True}
            rows = (await api.get(analysis + "/consumptions", params=params)).json()["items"]
            keys = [tuple(tag["name"] for tag in row["tags"]) for row in rows]
            assert keys == sorted(keys)
            page = (await api.get(analysis + "/consumptions", params={**params, "limit": 1, "offset": 1})).json()
            assert page["total"] == 5
            assert page["items"][0]["id"] == rows[1]["id"]
            filtered = (await api.get(analysis + "/consumptions", params={**params, "expense_tag_id": tags["餐饮"]["id"]})).json()["items"]
            assert sum(Decimal(row["net_amount"]) for row in filtered) == Decimal(160)

    asyncio.run(scenario())
