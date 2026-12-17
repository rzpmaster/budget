import asyncio

from sqlalchemy import select

from app.distribution.classification import SharedBudgetRoute, BudgetExpenseTag, migrate_shared_routes
from app.budget.models import AnnualBudget
from test_budget_api import add
from test_core_flow import client, context, organization, register  # noqa: F401
from test_expense_classification import fixture, expense


def test_shared_routes_across_years_future_projects_and_clear(context):
    application, db = context
    async def scenario():
        async with client(application) as api, client(application) as stranger:
            path, base, budget, tags, life, travel = await fixture(api)
            route_url = base + "/routing"
            config = (await api.get(base + "/classification")).json()
            target = next(target for target in config["routing_targets"] if target["name"] == life["name"])
            assert target["tag_ids"] == [tags["餐饮"]["id"]]
            original_version = budget["version"]
            changed = await api.put(route_url, json={"item_name": life["name"], "version": target["version"], "tag_ids": [tags["出行"]["id"]]})
            assert changed.status_code == 200, changed.text
            version = changed.json()["version"]
            assert (await api.get(f"{path}/{budget['id']}")).json()["version"] == original_version
            assert (await api.put(route_url, json={"item_name": life["name"], "version": target["version"], "tag_ids": []})).status_code == 409
            # A new year is created independently, without copying the prior budget.
            next_budget = (await api.post(path, json={"year": 2028, "name": "Next"})).json()
            next_budget, next_life = await add(api, path, next_budget, life["name"], "100")
            result = await api.post(f"{path}/{next_budget['id']}/lock", json={"version": next_budget["version"]})
            assert result.status_code == 200
            for year in [2027, 2028, 2029]:
                config = (await api.get(base + "/classification", params={"year": year})).json()
                target = next(target for target in config["routing_targets"] if target["name"] == life["name"])
                assert target["tag_ids"] == [tags["出行"]["id"]]
                assert target["years"] == [2027, 2028]
            for year, expected_id in [(2027, life["id"]), (2028, next_life["id"])]:
                fact = await expense(api, path, "Trip", occurred_on=f"{year}-03-01")
                assert (await api.put(base + "/labels", json={"items": [{"consumption_id": fact["id"], "version": 1, "tag_ids": [tags["出行"]["id"]]}]})).status_code == 200
                row = (await api.get(base + f"/record/{fact['id']}")).json()
                candidates = {candidate["item_id"] for candidate in row["candidates"]}
                assert expected_id in candidates
                assert (next_life["id"] if year == 2027 else life["id"]) not in candidates
            cleared = await api.put(route_url, json={"item_name": life["name"], "version": version, "tag_ids": []})
            assert cleared.status_code == 200
            # Startup migration must not reintroduce stale per-year links after a clear.
            migrate_shared_routes(db)
            db.commit()
            config = (await api.get(base + "/classification")).json()
            assert next(target for target in config["routing_targets"] if target["name"] == life["name"])["tag_ids"] == []
            assert (await api.put(route_url, json={"item_name": life["name"], "version": cleared.json()["version"], "tag_ids": ["foreign-tag"]})).status_code == 422
            # Other ledgers cannot see or edit this ledger's configuration.
            await register(stranger, "shared-route-stranger@example.test")
            foreign_org = await organization(stranger)
            foreign = f"/api/v1/organizations/{foreign_org}/distribution"
            assert (await stranger.get(base + "/classification")).status_code == 403
            assert (await stranger.get(foreign + "/classification")).json()["routing_targets"] == []
            assert (await stranger.put(foreign + "/routing", json={"item_name": life["name"], "version": 0, "tag_ids": [tags["餐饮"]["id"]]})).status_code == 422
    asyncio.run(scenario())


def test_migration_unions_legacy_years_and_is_idempotent(context):
    application, db = context
    async def scenario():
        async with client(application) as api:
            path, base, budget, tags, life, _ = await fixture(api)
            target = db.scalar(select(SharedBudgetRoute).where(SharedBudgetRoute.item_name == life["name"]))
            db.delete(target)
            next_budget = (await api.post(path, json={"year": 2028, "name": "Next"})).json()
            next_budget, next_life = await add(api, path, next_budget, life["name"], "100")
            db.add(BudgetExpenseTag(item_id=next_life["id"], tag_id=tags["出行"]["id"]))
            db.commit()
            migrate_shared_routes(db)
            db.commit()
            migrate_shared_routes(db)
            db.commit()
            targets = (await api.get(base + "/classification")).json()["routing_targets"]
            target = next(target for target in targets if target["name"] == life["name"])
            assert set(target["tag_ids"]) == {tags["餐饮"]["id"], tags["出行"]["id"]}
            assert len(list(db.scalars(select(SharedBudgetRoute).where(SharedBudgetRoute.item_name == life["name"])))) == 1
    asyncio.run(scenario())
