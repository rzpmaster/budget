import asyncio
from decimal import Decimal

from sqlalchemy import select

from app.budget.flatten import FlatBudgetMigration, flatten_budgets
from app.budget.models import AnnualBudget, BudgetItem, BudgetTag, BudgetItemTag, MonthlyAllocation
from app.budget.service import snapshot
from app.distribution.models import Distribution
from app.identity.models import Membership
from test_budget_api import add, setup
from test_core_flow import client, context, organization, register  # noqa: F401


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


def test_budget_tag_catalog_stays_shared_across_draft_locked_and_new_years(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            first_url = f"{path}/{budget['id']}"
            budget = (await api.post(f"{first_url}/tags", json={"version": budget["version"], "name": "Shared", "color": "#123456"})).json()
            tag = budget["tags"][0]
            budget, item = await add(api, path, budget, "Item", "100", tag_ids=[tag["id"]], allocations=[{"month": 1, "amount": "100"}])
            copied = await api.post(f"{first_url}/copy", json={"source_version": budget["version"], "year": 2028, "name": "Next"})
            assert copied.status_code == 201, copied.text
            second = copied.json()
            second_url = f"{path}/{second['id']}"
            second = (await api.post(f"{second_url}/lock", json={"version": second["version"]})).json()
            locked_at = second["locked_at"]
            second_tag = second["tags"][0]
            third = (await api.post(path, json={"year": 2029, "name": "Future"})).json()
            third_url = f"{path}/{third['id']}"
            assert [entry["name"] for entry in third["tags"]] == ["Shared"]
            response = await api.post(f"{second_url}/tags", json={"version": second["version"], "name": "Added locked", "color": "#abcdef"})
            assert response.status_code == 201, response.text
            second = response.json()
            response = await api.put(f"{second_url}/tags/{second_tag['id']}", json={"version": second["version"], "name": "Renamed", "color": "#2276b4"})
            assert response.status_code == 200, response.text
            second = response.json()
            response = await api.put(f"{second_url}/tags/{second_tag['id']}/group", json={"version": second["version"], "group_key": "group-2"})
            assert response.status_code == 200, response.text
            second = response.json()
            response = await api.put(f"{second_url}/tag-groups/order", json={"version": second["version"], "groups": ["group-2", "group-1"]})
            assert response.status_code == 200, response.text
            second = response.json()
            snapshots = [(await api.get(url)).json() for url in [first_url, second_url, third_url]]
            normalized = lambda value: {entry["name"]: (entry["color"], entry["group_key"]) for entry in value["tags"]}
            assert all(normalized(value) == normalized(second) for value in snapshots)
            assert all(value["group_order"] == ["group-2", "group-1"] for value in snapshots)
            assert snapshots[0]["items"][0]["tags"][0]["id"] == tag["id"]
            assert snapshots[1]["items"][0]["tags"][0]["id"] == second_tag["id"]
            assert snapshots[1]["status"] == "locked" and snapshots[1]["locked_at"] == locked_at
            added = next(entry for entry in second["tags"] if entry["name"] == "Added locked")
            response = await api.post(f"{second_url}/tags/{added['id']}/delete", json={"version": second["version"]})
            assert response.status_code == 200, response.text
            for url in [first_url, second_url, third_url]:
                value = (await api.get(url)).json()
                assert [entry["name"] for entry in value["tags"]] == ["Renamed"]
            for url in [first_url, second_url]:
                value = (await api.get(url)).json()
                assert Decimal(value["total"]) == 100
                assert value["items"][0]["allocations"] == item["allocations"]

    asyncio.run(scenario())


def test_shared_budget_tag_sync_conflict_rolls_back_every_year(context):
    from types import SimpleNamespace
    from unittest.mock import patch
    from sqlalchemy.sql.dml import Update

    application, db = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            url = f"{path}/{budget['id']}"
            budget = (await api.post(f"{url}/tags", json={"version": budget["version"], "name": "Shared"})).json()
            others = [(await api.post(path, json={"year": year, "name": str(year)})).json() for year in [2028, 2029]]
            urls = [url, *[f"{path}/{entry['id']}" for entry in others]]
            before = [(await api.get(current)).json() for current in urls]
            failing_id = sorted(entry["id"] for entry in others)[-1]
            execute = db.execute
            def conflict(statement, *args, **kwargs):
                if isinstance(statement, Update) and statement.table.name == "annual_budgets" and failing_id in statement.compile().params.values():
                    return SimpleNamespace(rowcount=0)
                return execute(statement, *args, **kwargs)
            with patch.object(db, "execute", side_effect=conflict):
                response = await api.post(f"{url}/tags", json={"version": budget["version"], "name": "Must rollback"})
            assert response.status_code == 409, response.text
            assert [(await api.get(current)).json() for current in urls] == before

    asyncio.run(scenario())


def test_shared_budget_tag_migration_preserves_legacy_labels_links_and_is_idempotent(context):
    from app.budget.service import migrate_shared_budget_tags

    application, db = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            first_url = f"{path}/{budget['id']}"
            budget = (await api.post(f"{first_url}/tags", json={"version": budget["version"], "name": "Shared", "color": "#123456"})).json()
            original_tag = budget["tags"][0]
            budget, item = await add(api, path, budget, "Item", "100", tag_ids=[original_tag["id"]], allocations=[{"month": 1, "amount": "100"}])
            target = (await api.post(f"{first_url}/copy", json={"source_version": budget["version"], "year": 2028, "name": "Newest"})).json()
            target_url = f"{path}/{target['id']}"
            target = (await api.post(f"{target_url}/lock", json={"version": target["version"]})).json()
            newest_tag = target["tags"][0]
            db.get(BudgetTag, newest_tag["id"]).color = "#2276b4"
            db.get(BudgetTag, newest_tag["id"]).group_key = "group-2"
            db.get(AnnualBudget, target["id"]).group_order = '["group-2"]'
            db.add(BudgetTag(budget_id=budget["id"], name="Legacy only", color="#654321", group_key="group-7"))
            db.commit()
            migrate_shared_budget_tags(db)
            first = (await api.get(first_url)).json()
            second = (await api.get(target_url)).json()
            assert {tag["name"] for tag in first["tags"]} == {"Shared", "Legacy only"}
            assert {tag["name"]: (tag["color"], tag["group_key"]) for tag in first["tags"]} == {tag["name"]: (tag["color"], tag["group_key"]) for tag in second["tags"]}
            assert next(tag for tag in first["tags"] if tag["name"] == "Shared")["color"] == "#2276b4"
            assert next(tag for tag in first["tags"] if tag["name"] == "Legacy only")["group_key"] == "group-2"
            assert first["items"][0]["tags"][0]["id"] == original_tag["id"]
            assert second["items"][0]["tags"][0]["id"] == newest_tag["id"]
            assert first["items"][0]["allocations"] == second["items"][0]["allocations"] == item["allocations"]
            assert Decimal(first["total"]) == Decimal(second["total"]) == 100
            assert second["status"] == "locked" and second["locked_at"] == target["locked_at"]
            migrate_shared_budget_tags(db)
            assert (await api.get(first_url)).json() == first
            assert (await api.get(target_url)).json() == second

    asyncio.run(scenario())


def test_budget_tag_colors_apply_across_years_but_not_across_ledgers(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            url = f"{path}/{budget['id']}"
            for name in ["Dining", "Travel"]:
                response = await api.post(f"{url}/tags", json={"version": budget["version"], "name": name, "color": "#123456"})
                assert response.status_code == 201
                budget = response.json()
            tag = next(tag for tag in budget["tags"] if tag["name"] == "Dining")
            budget, item = await add(api, path, budget, "Item", "100", tag_ids=[tag["id"]], allocations=[{"month": 1, "amount": "100"}])
            copied = await api.post(f"{url}/copy", json={"source_version": budget["version"], "year": 2028, "name": "Next"})
            assert copied.status_code == 201
            target = copied.json()
            target_url = f"{path}/{target['id']}"
            target = (await api.post(f"{target_url}/lock", json={"version": target["version"]})).json()
            old_target = target
            future = (await api.post(path, json={"year": 2029, "name": "Future"})).json()
            future_url = f"{path}/{future['id']}"
            assert {tag["name"] for tag in future["tags"]} == {"Dining", "Travel"}
            assert future["tags"][0]["color"] == "#123456"
            old_future = future
            foreign_org = await organization(api, "Color isolation")
            foreign_path = f"/api/v1/organizations/{foreign_org}/budgets"
            foreign = (await api.post(foreign_path, json={"year": 2027, "name": "Other"})).json()
            foreign_url = f"{foreign_path}/{foreign['id']}"
            foreign = (await api.post(f"{foreign_url}/tags", json={"version": foreign["version"], "name": "Dining", "color": "#abcdef"})).json()
            budget = (await api.get(url)).json()
            changed = await api.put(f"{url}/tags/{tag['id']}", json={"version": budget["version"], "name": "Dining", "color": "#fedcba"})
            assert changed.status_code == 200, changed.text
            budget = changed.json()
            target = (await api.get(target_url)).json()
            future = (await api.get(future_url)).json()
            assert next(tag for tag in target["tags"] if tag["name"] == "Dining")["color"] == "#fedcba"
            assert future["tags"][0]["color"] == "#fedcba"
            assert target["status"] == "locked" and target["locked_at"] == old_target["locked_at"]
            assert Decimal(target["total"]) == Decimal(old_target["total"]) == 100
            assert target["items"][0]["allocations"] == old_target["items"][0]["allocations"] == item["allocations"]
            assert target["items"][0]["tags"][0]["color"] == "#fedcba"
            assert target["version"] == old_target["version"] + 1
            stale = await api.put(f"{future_url}/tags/{future['tags'][0]['id']}", json={"version": old_future["version"], "name": "Dining", "color": "#000000"})
            assert stale.status_code == 409
            payload = {"version": target["version"], "items": [{"id": tag["id"], "color": "#b42222" if tag["name"] == "Dining" else "#2276b4"} for tag in target["tags"]]}
            reset = await api.put(f"{target_url}/tags/colors", json=payload)
            assert reset.status_code == 200, reset.text
            for current_url in [url, target_url, future_url]:
                current = (await api.get(current_url)).json()
                assert next(tag for tag in current["tags"] if tag["name"] == "Dining")["color"] == "#b42222"
            assert next(tag for tag in (await api.get(target_url)).json()["tags"] if tag["name"] == "Travel")["color"] == "#2276b4"
            assert (await api.get(foreign_url)).json() == foreign
            before = [(await api.get(current_url)).json() for current_url in [url, target_url, future_url]]
            assert (await api.put(f"{target_url}/tags/colors", json=payload)).status_code == 409
            assert [(await api.get(current_url)).json() for current_url in [url, target_url, future_url]] == before

    asyncio.run(scenario())


def test_budget_tag_groups_colors_first_group_copy_and_locked_tag_editing(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, budget = await setup(api)
            url = f"{path}/{budget['id']}"
            assert budget["group_order"] == []
            for name in ["Alpha", "Beta", "Gamma"]:
                response = await api.post(f"{url}/tags", json={"version": budget["version"], "name": name, "color": "#123456"})
                assert response.status_code == 201, response.text
                budget = response.json()
            assert all(tag["group_key"] == "group-1" for tag in budget["tags"])
            first, second = budget["tags"][:2]
            budget, item = await add(api, path, budget, "Item", "100", tag_ids=[first["id"]], allocations=[{"month": 1, "amount": "100"}])
            response = await api.put(f"{url}/tags/{second['id']}/group", json={"version": budget["version"], "group_key": "group-2"})
            assert response.status_code == 200, response.text
            budget = response.json()
            assert next(tag for tag in budget["tags"] if tag["id"] == second["id"])["color"] == second["color"]
            response = await api.put(f"{url}/tag-groups/order", json={"version": budget["version"], "groups": ["group-2", "group-1"]})
            assert response.status_code == 200, response.text
            budget = response.json()
            assert budget["group_order"] == ["group-2", "group-1"]
            response = await api.post(f"{url}/tags", json={"version": budget["version"], "name": "New tag"})
            assert response.status_code == 201, response.text
            budget = response.json()
            assert next(tag for tag in budget["tags"] if tag["name"] == "New tag")["group_key"] == "group-2"
            colors = {"version": budget["version"], "items": [{"id": tag["id"], "color": "#b42222"} for tag in budget["tags"]]}
            response = await api.put(f"{url}/tags/colors", json=colors)
            assert response.status_code == 200, response.text
            budget = response.json()
            assert all(tag["color"] == "#b42222" for tag in budget["tags"])
            assert budget["items"][0]["tags"][0]["color"] == "#b42222"
            assert Decimal(budget["total"]) == 100
            assert budget["items"][0]["allocations"] == item["allocations"]
            assert (await api.put(f"{url}/tags/colors", json=colors)).status_code == 409
            assert (await api.get(url)).json() == budget
            copied = await api.post(f"{url}/copy", json={"source_version": budget["version"], "year": 2028, "name": "Next year"})
            assert copied.status_code == 201, copied.text
            target = copied.json()
            assert target["group_order"] == budget["group_order"]
            assert {tag["name"]: (tag["group_key"], tag["color"]) for tag in target["tags"]} == {tag["name"]: (tag["group_key"], tag["color"]) for tag in budget["tags"]}
            assert not {tag["id"] for tag in target["tags"]} & {tag["id"] for tag in budget["tags"]}
            budget = (await api.get(url)).json()
            foreign = target["tags"][0]
            assert (await api.put(f"{url}/tags/{foreign['id']}/group", json={"version": budget["version"], "group_key": "group-3"})).status_code == 404
            locked = await api.post(f"{url}/lock", json={"version": budget["version"]})
            assert locked.status_code == 200, locked.text
            budget = locked.json()
            locked_before = budget
            response = await api.put(f"{url}/tags/{first['id']}/group", json={"version": budget["version"], "group_key": "group-3"})
            assert response.status_code == 200, response.text
            budget = response.json()
            response = await api.put(f"{url}/tag-groups/order", json={"version": budget["version"], "groups": ["group-3", "group-1", "group-2"]})
            assert response.status_code == 200, response.text
            budget = response.json()
            response = await api.put(f"{url}/tags/colors", json={**colors, "version": budget["version"]})
            assert response.status_code == 200, response.text
            budget = response.json()
            response = await api.post(f"{url}/tags", json={"version": budget["version"], "name": "Locked new"})
            assert response.status_code == 201, response.text
            budget = response.json()
            created = next(tag for tag in budget["tags"] if tag["name"] == "Locked new")
            response = await api.put(f"{url}/tags/{created['id']}", json={"version": budget["version"], "name": "Locked renamed", "color": "#2276b4"})
            assert response.status_code == 200, response.text
            budget = response.json()
            response = await api.post(f"{url}/tags/{created['id']}/delete", json={"version": budget["version"]})
            assert response.status_code == 200, response.text
            budget = response.json()
            assert budget["status"] == "locked" and budget["locked_at"] == locked_before["locked_at"]
            assert budget["total"] == locked_before["total"]
            assert budget["items"][0]["allocations"] == locked_before["items"][0]["allocations"]
            assert [tag["id"] for tag in budget["items"][0]["tags"]] == [tag["id"] for tag in locked_before["items"][0]["tags"]]
            assert (await api.put(f"{url}/items/{item['id']}", json={"version": budget["version"], "name": "Item", "amount": "200"})).status_code == 409
            assert (await api.put(f"{url}/items/{item['id']}/allocations", json={"version": budget["version"], "allocations": [{"month": 1, "amount": "50"}]})).status_code == 409
            assert (await api.post(f"{url}/items/{item['id']}/delete", json={"version": budget["version"]})).status_code == 409
            assert (await api.get(url)).json() == budget

    asyncio.run(scenario())


def test_budget_tag_groups_limit_atomic_colors_and_permissions(context):
    application, db = context

    async def scenario():
        async with client(application) as api, client(application) as member:
            path, budget = await setup(api)
            url = f"{path}/{budget['id']}"
            for index in range(8):
                result = await api.post(f"{url}/tags", json={"version": budget["version"], "name": f"Tag {index}", "color": "#123456"})
                assert result.status_code == 201
                budget = result.json()
            entries = list(budget["tags"])
            for index in range(1, 7):
                result = await api.put(f"{url}/tags/{entries[index]['id']}/group", json={"version": budget["version"], "group_key": f"group-{index + 1}"})
                assert result.status_code == 200, result.text
                budget = result.json()
            assert len({tag["group_key"] for tag in budget["tags"]}) == 7
            result = await api.put(f"{url}/tags/{entries[0]['id']}/group", json={"version": budget["version"], "group_key": "group-8"})
            assert result.status_code == 422, result.text
            assert (await api.get(url)).json() == budget
            for items in [[{"id": entries[0]["id"], "color": "#b42222"}, {"id": "foreign", "color": "#123456"}],
                          [{"id": entries[0]["id"], "color": "#b42222"}] * 2,
                          [{"id": entries[0]["id"], "color": "red"}]]:
                result = await api.put(f"{url}/tags/colors", json={"version": budget["version"], "items": items})
                assert result.status_code in {404, 422}, result.text
                assert (await api.get(url)).json() == budget
            member_id = await register(member, "budget-tag-manager-member@example.test")
            db.add(Membership(organization_id=path.split("/")[4], user_id=member_id))
            db.commit()
            assert (await member.get(url)).status_code == 200
            assert (await member.put(f"{url}/tags/{entries[0]['id']}/group", json={"version": budget["version"], "group_key": "group-2"})).status_code == 403
            assert (await member.put(f"{url}/tag-groups/order", json={"version": budget["version"], "groups": ["group-2", "group-1"]})).status_code == 403
            assert (await member.put(f"{url}/tags/colors", json={"version": budget["version"], "items": [{"id": entries[0]["id"], "color": "#b42222"}]})).status_code == 403
            assert (await api.get(url)).json() == budget

    asyncio.run(scenario())


def test_budget_tag_group_migration_preserves_old_rows_and_is_idempotent():
    from sqlalchemy import create_engine, inspect, text
    from app.migrate import migrate_budget_tag_groups

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE annual_budgets (id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE budget_tags (id VARCHAR(36) PRIMARY KEY, name VARCHAR(120))"))
        connection.execute(text("INSERT INTO annual_budgets (id) VALUES ('old-budget')"))
        connection.execute(text("INSERT INTO budget_tags (id, name) VALUES ('old-tag', 'Existing')"))
    migrate_budget_tag_groups(engine)
    migrate_budget_tag_groups(engine)
    assert "group_order" in {column["name"] for column in inspect(engine).get_columns("annual_budgets")}
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id, group_order FROM annual_budgets")).one() == ("old-budget", "[]")
        assert connection.execute(text("SELECT id, name, group_key FROM budget_tags")).one() == ("old-tag", "Existing", None)
    engine.dispose()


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
