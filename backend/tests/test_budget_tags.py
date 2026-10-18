import asyncio
from decimal import Decimal

from sqlalchemy import select

from app.budget.flatten import FlatBudgetMigration, flatten_budgets
from app.budget.models import AnnualBudget, BudgetItem, BudgetTag, BudgetItemTag, MonthlyAllocation
from app.budget.service import snapshot
from app.distribution.models import Distribution
from test_budget_api import add, setup
from test_core_flow import client, context  # noqa: F401


def test_tags_multiselect_color_scope_copy_and_delete(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            url = f"{path}/{budget['id']}"
            for name, color in [("固定开支", "#416d5c"), ("养车", "#b56248")]:
                response = await api.post(f"{url}/tags", json={"version": budget["version"], "name": name, "color": color})
                assert response.status_code == 201, response.text
                budget = response.json()
            ids = [tag["id"] for tag in budget["tags"]]
            budget, item = await add(api, path, budget, "停车费", "100", tag_ids=ids,
                                     allocations=[{"month": 1, "amount": "100"}])
            assert len(item["tags"]) == 2 and item["parent_id"] is None
            assert Decimal(budget["total"]) == 100  # Multiple tags never multiply totals.
            for extra in [{"tag_ids": [ids[0], ids[0]]}, {"tag_ids": ["foreign-tag"]}, {"color": "#ffffff"}]:
                result = await api.put(f"{url}/items/{item['id']}", json={"version": budget["version"], "name": "停车费", "amount": "100", **extra})
                assert result.status_code == 422
                assert (await api.get(url)).json() == budget
            tag = budget["tags"][0]
            result = await api.put(f"{url}/tags/{tag['id']}", json={"version": budget["version"], "name": "车辆", "color": "#123456"})
            assert result.status_code == 200
            budget = result.json()
            assert next(value for value in budget["items"][0]["tags"] if value["id"] == tag["id"])["color"] == "#123456"
            copied = await api.post(f"{url}/copy", json={"source_version": budget["version"], "year": 2028, "name": "下一年"})
            assert copied.status_code == 201
            target = copied.json()
            assert len(target["items"][0]["tags"]) == 2
            assert not set(ids) & {value["id"] for value in target["tags"]}
            foreign = target["tags"][0]
            assert (await api.post(f"{url}/tags/{foreign['id']}/delete", json={"version": budget["version"]})).status_code == 404
            deleted = await api.post(f"{url}/tags/{tag['id']}/delete", json={"version": budget["version"]})
            assert deleted.status_code == 200
            assert len(deleted.json()["items"]) == 1
            assert len(deleted.json()["items"][0]["tags"]) == 1
            assert deleted.json()["items"][0]["allocations"] == item["allocations"]
            assert (await api.post(f"{url}/tags/{tag['id']}/delete", json={"version": budget["version"]})).status_code == 409

    asyncio.run(scenario())


def test_legacy_conversion_preserves_amount_months_ids_and_is_idempotent(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            path, initial = await setup(api)
            budget = db.get(AnnualBudget, initial["id"])
            db.delete(db.get(FlatBudgetMigration, budget.id))  # Simulate an old database.
            parent = BudgetItem(budget_id=budget.id, name="固定开支", amount=Decimal("120"), color="#123456")
            empty = BudgetItem(budget_id=budget.id, name="养车", amount=None, color="#abcdef")
            db.add_all([parent, empty])
            db.flush()
            child = BudgetItem(budget_id=budget.id, parent_id=parent.id, name="房租", amount=Decimal("100"))
            db.add(child)
            db.flush()
            db.add(MonthlyAllocation(item_id=child.id, month=1, amount=Decimal("100")))
            db.commit()
            result = await api.post(path.replace("/budgets", "/consumptions"), json={"amount": "10", "occurred_on": "2027-01-01"})
            assert result.status_code == 201
            fact_id = result.json()["id"]
            db.add(Distribution(consumption_id=fact_id, organization_id=budget.organization_id, budget_id=budget.id, item_id=child.id, state="project", assigned_by=budget.created_by))
            db.commit()
            before = snapshot(db, budget)
            flatten_budgets(db)
            after = snapshot(db, budget)
            assert before.total is None  # The old empty category had an unspecified total.
            assert next(item for item in before.items if item.id == parent.id).effective_amount == after.total == 120
            assert all(item.parent_id is None for item in after.items)
            moved = next(item for item in after.items if item.id == child.id)
            assert moved.allocations[0].amount == 100 and moved.allocations[0].month == 1
            assert moved.tags[0].name == "固定开支" and moved.tags[0].color == "#123456"
            remainder = next(item for item in after.items if item.id == parent.id)
            assert remainder.amount == 20
            assert {tag.name for tag in after.tags} == {"固定开支", "养车"}
            assert db.get(BudgetItem, empty.id).deleted_at is not None
            flatten_budgets(db)
            assert snapshot(db, budget) == after
            assert len(db.scalars(select(BudgetItemTag)).all()) == 2
            assert len(db.scalars(select(BudgetTag)).all()) == 2
            assert db.get(Distribution, fact_id).item_id == child.id

    asyncio.run(scenario())
