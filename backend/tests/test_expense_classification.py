import asyncio

from sqlalchemy import select

from app.consumption.models import Consumption
from app.consumption.refunds import RefundLink
from app.distribution.models import Distribution
from app.distribution.classification import BudgetExpenseTag, ExpenseTag, ExpenseTagLayout
from app.identity.models import Membership
from test_budget_api import add, setup
from test_core_flow import client, context, organization, register  # noqa: F401


async def fixture(api):
    path, budget = await setup(api)
    base = path.replace("/budgets", "/distribution")
    tags = {}
    for name in ["餐饮", "出行", "住宿"]:
        result = await api.post(f"{base}/tags", json={"name": name, "color": "#416d5c"})
        assert result.status_code == 201, result.text
        tags[name] = result.json()
    budget, life = await add(api, path, budget, "生活费", "1000")
    budget, travel = await add(api, path, budget, "旅游", "2000")
    budget = (await api.post(f"{path}/{budget['id']}/lock", json={"version": budget["version"]})).json()
    for item, tag_ids in [(life, [tags["餐饮"]["id"]]), (travel, [tag["id"] for tag in tags.values()])]:
        result = await api.put(f"{base}/routing/{item['id']}", json={"budget_version": budget["version"], "tag_ids": tag_ids})
        assert result.status_code == 200, result.text
        budget = (await api.get(f"{path}/{budget['id']}")).json()
    return path, base, budget, tags, life, travel


async def expense(api, path, merchant, **extra):
    result = await api.post(path.replace("/budgets", "/consumptions"), json={"amount": "20", "occurred_on": "2027-03-01", "merchant": merchant, **extra})
    assert result.status_code == 201, result.text
    return result.json()


def test_merchant_rules_many_to_many_candidates_manual_overrides_and_copy(context):
    application, db = context
    async def scenario():
        async with client(application) as api:
            path, base, budget, tags, life, travel = await fixture(api)
            fact = await expense(api, path, "支付宝-上海拉扎斯信息科技有限公司")
            food = await api.post(f"{base}/rules", json={"keyword": "上海拉扎斯信息科技有限公司", "tag_id": tags["餐饮"]["id"]})
            assert food.status_code == 201
            ride = await api.post(f"{base}/rules", json={"keyword": "滴滴出行科技有限公司", "match": "equals", "tag_id": tags["出行"]["id"]})
            assert ride.status_code == 201
            matched_ride = await expense(api, path, "滴滴出行科技有限公司")
            not_exact = await expense(api, path, "支付-滴滴出行科技有限公司")
            # GET derives labels for existing and new transactions without assigning them.
            queue = (await api.get(base, params={"year": 2027})).json()
            rows = {row["consumption"]["id"]: row for row in queue["items"]}
            assert rows[fact["id"]]["tag_source"] == "rule"
            assert {row["item_id"] for row in rows[fact["id"]]["candidates"]} == {life["id"], travel["id"]}
            assert [row["item_id"] for row in rows[matched_ride["id"]]["candidates"]] == [travel["id"]]
            assert rows[not_exact["id"]]["tags"] == []
            assert not db.scalars(select(Distribution)).all()
            page = (await api.get(base, params={"tag_id": tags["餐饮"]["id"], "year": 2027, "limit": 1})).json()
            assert page["total"] == 1 and page["items"][0]["consumption"]["id"] == fact["id"]
            assert (await api.get(base, params={"tag_id": "__untagged__", "year": 2027})).json()["total"] == 1
            assigned = await api.put(base, json={"consumption_id": fact["id"], "version": 1, "state": "project", "budget_id": budget["id"], "budget_version": budget["version"], "item_id": life["id"]})
            assert assigned.status_code == 200
            overridden = await api.put(f"{base}/labels", json={"items": [{"consumption_id": fact["id"], "version": 2, "tag_ids": [tags["住宿"]["id"]]}]})
            assert overridden.status_code == 200
            row = next(row for row in (await api.get(base)).json()["items"] if row["consumption"]["id"] == fact["id"])
            assert row["tag_source"] == "manual" and row["tags"][0]["name"] == "住宿"
            assert [value["item_id"] for value in row["candidates"]] == [travel["id"]]
            assert row["item_id"] == life["id"]  # Retagging cannot move an existing assignment.
            assert (await api.put(f"{base}/labels", json={"items": [{"consumption_id": fact["id"], "version": 3, "use_rules": True}]})).status_code == 200
            restored = next(row for row in (await api.get(base)).json()["items"] if row["consumption"]["id"] == fact["id"])
            assert restored["tag_source"] == "rule" and len(restored["candidates"]) == 2
            assert restored["item_id"] == life["id"]
            # Manual empty labels suppress rules until explicitly restored.
            assert (await api.put(f"{base}/labels", json={"items": [{"consumption_id": matched_ride["id"], "version": 1, "tag_ids": []}]})).status_code == 200
            empty = next(row for row in (await api.get(base)).json()["items"] if row["consumption"]["id"] == matched_ride["id"])
            assert empty["tag_source"] == "manual" and empty["tags"] == [] and empty["candidates"] == []
            # A copied year's item receives the routing associations, with independent item IDs.
            copied = await api.post(f"{path}/{budget['id']}/copy", json={"source_version": budget["version"], "year": 2028, "name": "下一年"})
            assert copied.status_code == 201
            next_life = next(item for item in copied.json()["items"] if item["name"] == "生活费")
            assert db.get(BudgetExpenseTag, (next_life["id"], tags["餐饮"]["id"])) is not None
    asyncio.run(scenario())


def test_classification_scope_stale_batch_rollback_and_linked_refund(context):
    application, db = context
    async def scenario():
        async with client(application) as api, client(application) as member:
            path, base, budget, tags, life, travel = await fixture(api)
            first = await expense(api, path, "商户甲")
            second = await expense(api, path, "商户乙")
            requests = [{"consumption_id": fact["id"], "version": 1, "tag_ids": [tags["餐饮"]["id"]]} for fact in [first, second]]
            # Whichever row sorts first is rolled back if the other row is stale.
            requests[1]["version"] = 99
            assert (await api.put(f"{base}/labels", json={"items": requests})).status_code == 409
            assert all(row["consumption"]["version"] == 1 and not row["tags"] for row in (await api.get(base)).json()["items"])
            requests[1]["version"] = 1
            assert (await api.put(f"{base}/labels", json={"items": requests})).status_code == 200
            assert (await api.put(f"{base}/labels", json={"items": requests})).status_code == 409
            assert (await api.put(f"{base}/routing/{life['id']}", json={"budget_version": 1, "tag_ids": []})).status_code == 409
            assert (await api.put(f"{base}/routing/{life['id']}", json={"budget_version": budget["version"], "tag_ids": ["foreign-tag"]})).status_code == 422
            user_id = await register(member, "classification-member@example.test")
            org_id = path.split("/")[-2]
            db.add(Membership(organization_id=org_id, user_id=user_id))
            db.commit()
            assert (await member.get(f"{base}/classification", params={"year": 2027})).status_code == 200
            assert (await member.get(f"{base}/classification/export")).status_code == 403
            assert (await member.post(f"{base}/classification/import", json={"format": "merchant-rules", "version": 1, "tags": [], "rules": []})).status_code == 403
            assert (await member.post(f"{base}/tags", json={"name": "无权限"})).status_code == 403
            assert (await member.put(f"{base}/labels", json={"items": [{"consumption_id": first["id"], "version": 2, "tag_ids": []}]})).status_code == 403
            foreign = await organization(api, "另一个账本")
            foreign_base = f"/api/v1/organizations/{foreign}/distribution"
            assert (await api.get(foreign_base, params={"tag_id": tags["餐饮"]["id"]})).status_code == 404
            assert (await api.post(f"{foreign_base}/rules", json={"keyword": "跨账本", "tag_id": tags["餐饮"]["id"]})).status_code == 422
            assert (await api.put(f"{foreign_base}/routing/{life['id']}", json={"budget_version": budget["version"], "tag_ids": []})).status_code == 404
            refund = await expense(api, path, "退款", kind="refund", amount="5")
            db.add(RefundLink(refund_id=refund["id"], original_id=first["id"], organization_id=org_id))
            db.commit()
            assert (await api.put(f"{base}/labels", json={"items": [{"consumption_id": refund["id"], "version": 1, "tag_ids": []}]})).status_code == 422
            assert refund["id"] not in {row["consumption"]["id"] for row in (await api.get(base)).json()["items"]}
            deleted = await api.post(f"{base}/tags/{tags['餐饮']['id']}/delete", json={"version": tags["餐饮"]["version"]})
            assert deleted.status_code == 200
            assert (await api.post(f"{base}/tags/{tags['餐饮']['id']}/delete", json={"version": 1})).status_code == 404
            assert all(not row["tags"] for row in (await api.get(base)).json()["items"])
    asyncio.run(scenario())


def test_merchant_rule_bundle_is_portable_and_merges_idempotently(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            _, source, _, tags, _, _ = await fixture(api)
            routing_before = {(link.item_id, link.tag_id)
                              for link in db.scalars(select(BudgetExpenseTag))}
            for tag_name in ["餐饮", "餐饮", "出行"]:
                response = await api.post(f"{source}/rules", json={
                    "keyword": "共享商户", "tag_id": tags[tag_name]["id"],
                })
                assert response.status_code == 201, response.text

            exported = await api.get(f"{source}/classification/export")
            assert exported.status_code == 200, exported.text
            bundle = exported.json()
            assert set(bundle) == {"format", "version", "tags", "rules"}
            assert all(set(tag) == {"name", "color"} for tag in bundle["tags"])
            assert all(set(rule) == {"keyword", "match", "tag_name", "enabled"}
                       for rule in bundle["rules"])
            assert bundle["format"] == "merchant-rules" and bundle["version"] == 1
            assert {tag["name"] for tag in bundle["tags"]} == {"餐饮", "出行"}
            assert all("id" not in rule and "tag_id" not in rule for rule in bundle["rules"])
            assert len(bundle["rules"]) == 3

            target_org = await organization(api, "导入规则目标")
            target = f"/api/v1/organizations/{target_org}/distribution"
            existing = await api.post(f"{target}/tags", json={"name": "餐饮", "color": "#123456"})
            assert existing.status_code == 201, existing.text

            imported = await api.post(f"{target}/classification/import", json=bundle)
            assert imported.status_code == 200, imported.text
            assert imported.json() == {
                "tags_created": 1, "tags_reused": 1,
                "rules_created": 2, "rules_skipped": 1,
            }
            config = (await api.get(f"{target}/classification", params={"year": 2027})).json()
            assert next(tag for tag in config["tags"] if tag["name"] == "餐饮")["color"] == "#123456"
            assert len(config["rules"]) == 2
            assert {rule["tag_id"] for rule in config["rules"]} == {
                tag["id"] for tag in config["tags"] if tag["name"] in {"餐饮", "出行"}
            }

            repeated = await api.post(f"{target}/classification/import", json=bundle)
            assert repeated.status_code == 200, repeated.text
            assert repeated.json() == {
                "tags_created": 0, "tags_reused": 2,
                "rules_created": 0, "rules_skipped": 3,
            }
            assert {(link.item_id, link.tag_id)
                    for link in db.scalars(select(BudgetExpenseTag))} == routing_before

            for invalid in [
                {**bundle, "version": 2},
                {**bundle, "tags": bundle["tags"] + [bundle["tags"][0]]},
                {**bundle, "rules": [{**bundle["rules"][0], "tag_name": "缺失标签"}]},
            ]:
                response = await api.post(f"{target}/classification/import", json=invalid)
                assert response.status_code == 422, response.text
                unchanged = (await api.get(f"{target}/classification", params={"year": 2027})).json()
                assert unchanged == config

            deleted = await api.post(f"{source}/tags/{tags['餐饮']['id']}/delete", json={"version": 1})
            assert deleted.status_code == 200, deleted.text
            active_bundle = (await api.get(f"{source}/classification/export")).json()
            assert {tag["name"] for tag in active_bundle["tags"]} == {"出行"}
            assert [rule["tag_name"] for rule in active_bundle["rules"]] == ["出行"]

    asyncio.run(scenario())


def test_default_rules_seed_empty_ledger_once_and_preserve_existing_tags(context, monkeypatch):
    from app.core.config import settings
    from app.distribution.default_rules import load_default_rules, seed_default_rules
    from app.distribution.classification import MerchantTagRule

    application, db = context

    async def scenario():
        async with client(application) as api:
            user_id = await register(api, "defaults-owner@example.test")
            org_id = await organization(api, "Default rules")
            base = f"/api/v1/organizations/{org_id}/distribution"
            bundle = load_default_rules()
            first = bundle.tags[0]
            existing = await api.post(f"{base}/tags", json={"name": first.name, "color": "#123456"})
            assert existing.status_code == 201
            monkeypatch.setattr(settings, "default_rules_enabled", True)
            result = seed_default_rules(db, org_id, user_id)
            db.commit()
            assert result is not None and result["rules_created"] > 0
            config = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert next(tag for tag in config["tags"] if tag["name"] == first.name)["color"] == "#123456"
            assert not db.scalars(select(BudgetExpenseTag)).all()
            assert {tag.name for tag in bundle.tags} <= {tag["name"] for tag in config["tags"]}
            assert all(rule["tag_id"] in {tag["id"] for tag in config["tags"]} for rule in config["rules"])
            assert seed_default_rules(db, org_id, user_id) is None
            db.commit()
            assert (await api.get(f"{base}/classification", params={"year": 2027})).json() == config
            for rule in db.scalars(select(MerchantTagRule).where(MerchantTagRule.organization_id == org_id)):
                rule.enabled = False
            db.commit()
            assert seed_default_rules(db, org_id, user_id) is None

    asyncio.run(scenario())


def test_default_rules_apply_to_new_ledger_and_existing_empty_ledgers(context, monkeypatch):
    from app.core.config import settings
    from app.distribution.default_rules import seed_existing_organizations

    application, db = context

    async def scenario():
        async with client(application) as api:
            await register(api, "default-deployment@example.test")
            empty = await organization(api, "Existing empty")
            custom = await organization(api, "Existing custom")
            base = f"/api/v1/organizations/{custom}/distribution"
            tag = (await api.post(f"{base}/tags", json={"name": "Custom tag"})).json()
            assert (await api.post(f"{base}/rules", json={"keyword": "Custom merchant", "tag_id": tag["id"]})).status_code == 201
            before = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            monkeypatch.setattr(settings, "default_rules_enabled", True)
            seed_existing_organizations(db)
            db.commit()
            assert (await api.get(f"/api/v1/organizations/{empty}/distribution/classification", params={"year": 2027})).json()["rules"]
            assert (await api.get(f"{base}/classification", params={"year": 2027})).json() == before
            created = await organization(api, "Brand new")
            assert (await api.get(f"/api/v1/organizations/{created}/distribution/classification", params={"year": 2027})).json()["rules"]
            seed_existing_organizations(db)
            db.commit()
            assert (await api.get(f"{base}/classification", params={"year": 2027})).json() == before

    asyncio.run(scenario())


def test_default_rules_roll_back_with_new_ledger(context, monkeypatch):
    from app.core.config import settings
    from app.distribution.classification import MerchantTagRule
    from app.distribution.default_rules import seed_default_rules
    from app.identity.models import Organization

    application, db = context

    async def scenario():
        async with client(application) as api:
            user_id = await register(api, "defaults-rollback@example.test")
            monkeypatch.setattr(settings, "default_rules_enabled", True)
            ledger = Organization(name="Rolled back defaults")
            db.add(ledger)
            db.flush()
            ledger_id = ledger.id
            db.add(Membership(organization_id=ledger_id, user_id=user_id, role="admin"))
            assert seed_default_rules(db, ledger_id, user_id)["rules_created"] > 0
            db.rollback()
            assert db.get(Organization, ledger_id) is None
            assert not db.scalars(select(ExpenseTag).where(ExpenseTag.organization_id == ledger_id)).all()
            assert not db.scalars(select(MerchantTagRule).where(MerchantTagRule.organization_id == ledger_id)).all()
            assert not db.scalars(select(BudgetExpenseTag)).all()

    asyncio.run(scenario())


def test_moving_tags_keeps_inferred_group_order_and_appends_new_groups(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            _, base, _, _, _, _ = await fixture(api)
            entries = []
            for name, group in [("A-leading", "group-1"), ("B-leading", "group-2"),
                                ("C-leading", "group-3"), ("D-stays", "group-1")]:
                created = await api.post(f"{base}/tags", json={"name": name})
                assert created.status_code == 201
                entry = created.json()
                db.get(ExpenseTag, entry["id"]).group_key = group
                db.commit()
                entries.append(entry)
            before = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert before["group_order"] == ["group-1", "group-2", "group-3"]
            assert before["group_order_version"] == 0
            response = await api.put(f"{base}/tags/{entries[0]['id']}/group", json={"version": 1, "group_key": "group-2"})
            assert response.status_code == 200, response.text
            after = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert after["group_order"] == before["group_order"]
            assert after["group_order_version"] > 0
            layout = db.get(ExpenseTagLayout, base.split("/")[4])
            assert layout is not None
            layout.group_order = '["group-1"]'
            db.commit()
            response = await api.put(f"{base}/tags/{entries[1]['id']}/group", json={"version": 1, "group_key": "group-3"})
            assert response.status_code == 200, response.text
            assert (await api.get(f"{base}/classification", params={"year": 2027})).json()["group_order"] == before["group_order"]
            response = await api.put(f"{base}/tags/{entries[0]['id']}/group", json={"version": 2, "group_key": "group-4"})
            assert response.status_code == 200, response.text
            added = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert added["group_order"] == [*before["group_order"], "group-4"]
            requested = ["group-4", "group-3", "group-2", "group-1"]
            result = await api.put(f"{base}/tag-groups/order", json={"version": added["group_order_version"], "groups": requested})
            assert result.status_code == 200, result.text
            assert (await api.get(f"{base}/classification", params={"year": 2027})).json()["group_order"] == requested

    asyncio.run(scenario())


def test_move_tag_group_rolls_back_when_group_order_changes(context):
    from types import SimpleNamespace
    from unittest.mock import patch
    from sqlalchemy.sql.dml import Update

    application, db = context

    async def scenario():
        async with client(application) as api:
            _, base, _, tags, _, _ = await fixture(api)
            url = f"{base}/tags/{tags['餐饮']['id']}/group"
            assert (await api.put(url, json={"version": 1, "group_key": "group-2"})).status_code == 200
            before = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            execute = db.execute
            def conflict(statement, *args, **kwargs):
                if isinstance(statement, Update) and statement.table.name == "expense_tag_layouts":
                    return SimpleNamespace(rowcount=0)
                return execute(statement, *args, **kwargs)
            with patch.object(db, "execute", side_effect=conflict):
                response = await api.put(url, json={"version": 2, "group_key": "group-3"})
            assert response.status_code == 409, response.text
            assert (await api.get(f"{base}/classification", params={"year": 2027})).json() == before

    asyncio.run(scenario())


def test_new_and_imported_expense_tags_default_to_first_visible_group(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            _, base, _, tags, _, _ = await fixture(api)
            assert all(tag["group_key"] == "group-1" for tag in tags.values())
            moved = await api.put(f"{base}/tags/{tags['餐饮']['id']}/group", json={"version": 1, "group_key": "group-2"})
            assert moved.status_code == 200, moved.text
            version = (await api.get(f"{base}/classification", params={"year": 2027})).json()["group_order_version"]
            response = await api.put(f"{base}/tag-groups/order", json={"version": version, "groups": ["group-2", "group-1"]})
            assert response.status_code == 200, response.text
            created = await api.post(f"{base}/tags", json={"name": "保险"})
            assert created.status_code == 201, created.text
            assert created.json()["group_key"] == "group-2"
            bundle = {"format": "merchant-rules", "version": 1,
                      "tags": [{"name": "Travel", "color": "#537d58"}],
                      "rules": [{"keyword": "Test", "match": "contains", "tag_name": "Travel"}]}
            assert (await api.post(f"{base}/classification/import", json=bundle)).status_code == 200
            config = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert next(tag for tag in config["tags"] if tag["name"] == "Travel")["group_key"] == "group-2"
            groups = [f"group-{index}" for index in range(1, 1002)]
            ordered = await api.put(f"{base}/tag-groups/order", json={"version": response.json()["version"], "groups": groups})
            assert ordered.status_code == 200, ordered.text
            assert len(ordered.json()["groups"]) == 1001

    asyncio.run(scenario())


def test_expense_tag_groups_stop_at_seven_without_recoloring(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            _, base, _, tags, _, _ = await fixture(api)
            for index in range(2, 8):
                created = await api.post(f"{base}/tags", json={"name": f"Group tag {index}"})
                assert created.status_code == 201
                entry = created.json()
                moved = await api.put(f"{base}/tags/{entry['id']}/group", json={"version": 1, "group_key": f"group-{index}"})
                assert moved.status_code == 200, moved.text
                assert moved.json()["color"] == entry["color"]
            before = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert len({tag["group_key"] for tag in before["tags"]}) == 7
            tag = tags["餐饮"]
            rejected = await api.put(f"{base}/tags/{tag['id']}/group", json={"version": 1, "group_key": "group-8"})
            assert rejected.status_code == 422, rejected.text
            assert (await api.get(f"{base}/classification", params={"year": 2027})).json() == before
            assert (await api.put(f"{base}/tag-groups/order", json={"version": before["group_order_version"], "groups": [f"group-{index}" for index in range(1, 9)]})).status_code == 200
            moved = await api.put(f"{base}/tags/{tag['id']}/group", json={"version": 1, "group_key": "group-2"})
            assert moved.status_code == 200, moved.text
            assert moved.json()["color"] == tag["color"]

    asyncio.run(scenario())


def test_empty_historical_groups_do_not_consume_group_limit(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            _, base, _, tags, _, _ = await fixture(api)
            for index in range(2, 7):
                entry = (await api.post(f"{base}/tags", json={"name": f"Occupied {index}"})).json()
                assert (await api.put(f"{base}/tags/{entry['id']}/group", json={"version": 1, "group_key": f"group-{index}"})).status_code == 200
            config = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            reserved = await api.put(f"{base}/tag-groups/order", json={"version": config["group_order_version"], "groups": [f"group-{index}" for index in range(1, 10)]})
            assert reserved.status_code == 200, reserved.text
            version = reserved.json()["version"]
            tag = tags["餐饮"]
            moved = await api.put(f"{base}/tags/{tag['id']}/group", json={"version": 1, "group_key": "group-9"})
            assert moved.status_code == 200, moved.text
            config = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert len({entry["group_key"] for entry in config["tags"]}) == 7
            assert config["group_order_version"] == version + 1
            other = tags["出行"]
            rejected = await api.put(f"{base}/tags/{other['id']}/group", json={"version": 1, "group_key": "group-8"})
            assert rejected.status_code == 422, rejected.text
            assert (await api.get(f"{base}/classification", params={"year": 2027})).json() == config

    asyncio.run(scenario())


def test_existing_over_limit_groups_can_be_merged_without_data_loss(context):
    application, db = context

    async def scenario():
        async with client(application) as api:
            _, base, _, _, _, _ = await fixture(api)
            for index in range(1, 9):
                entry = (await api.post(f"{base}/tags", json={"name": f"Legacy {index}"})).json()
                db.get(ExpenseTag, entry["id"]).group_key = f"group-{index}"
                db.commit()
            before = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert len({tag["group_key"] for tag in before["tags"]}) == 8
            last = next(tag for tag in before["tags"] if tag["group_key"] == "group-8")
            moved = await api.put(f"{base}/tags/{last['id']}/group", json={"version": last["version"], "group_key": "group-1"})
            assert moved.status_code == 200, moved.text
            after = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert len({tag["group_key"] for tag in after["tags"]}) == 7
            assert len(after["tags"]) == len(before["tags"])
            assert {tag["id"]: tag["color"] for tag in after["tags"]} == {tag["id"]: tag["color"] for tag in before["tags"]}

    asyncio.run(scenario())


def test_custom_expense_tag_groups_can_be_created_up_to_seven(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            _, base, _, tags, _, _ = await fixture(api)
            entries = list(tags.values())
            for index in range(4):
                response = await api.post(f"{base}/tags", json={"name": f"Custom tag {index}"})
                assert response.status_code == 201
                entries.append(response.json())
            groups = [f"custom-{index:024x}" for index in range(7)]
            for entry, group in zip(entries, groups):
                response = await api.put(f"{base}/tags/{entry['id']}/group", json={"version": 1, "group_key": group})
                assert response.status_code == 200, response.text
            version = (await api.get(f"{base}/classification", params={"year": 2027})).json()["group_order_version"]
            response = await api.put(f"{base}/tag-groups/order", json={"version": version, "groups": groups[::-1]})
            assert response.status_code == 200, response.text
            config = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert config["group_order"] == groups[::-1]
            assert {entry["group_key"] for entry in config["tags"]} == set(groups)
            assert len(config["group_order"]) == 7
            invalid = await api.put(f"{base}/tags/{entries[0]['id']}/group", json={"version": 2, "group_key": "bad group"})
            assert invalid.status_code == 422

    asyncio.run(scenario())


def test_expense_tag_layout_order_migration_widens_existing_postgresql_column():
    from unittest.mock import MagicMock, patch
    from sqlalchemy import String, Text
    from app.migrate import migrate_expense_tag_layout_order

    engine = MagicMock()
    engine.dialect.name = "sqlite"
    with patch("app.migrate.inspect") as inspector:
        migrate_expense_tag_layout_order(engine)
        inspector.assert_not_called()
        engine.begin.assert_not_called()
        engine.dialect.name = "postgresql"
        inspector.return_value.get_columns.return_value = [{"name": "group_order", "type": String(256)}]
        migrate_expense_tag_layout_order(engine)
        statement = engine.begin.return_value.__enter__.return_value.execute.call_args.args[0]
        assert str(statement) == "ALTER TABLE expense_tag_layouts ALTER COLUMN group_order TYPE TEXT"
        engine.reset_mock()
        inspector.return_value.get_columns.return_value = [{"name": "group_order", "type": Text()}]
        migrate_expense_tag_layout_order(engine)
        engine.begin.assert_not_called()


def test_expense_tag_group_order_is_persistent_scoped_and_versioned(context):
    application, db = context

    async def scenario():
        async with client(application) as api, client(application) as member:
            _, base, _, _, _, _ = await fixture(api)
            before = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert before["group_order"] == ["group-1"] and before["group_order_version"] == 0
            payload = {"version": 0, "groups": ["travel", "food", "home"]}
            response = await api.put(f"{base}/tag-groups/order", json=payload)
            assert response.status_code == 200, response.text
            assert response.json() == {"groups": payload["groups"], "version": 1}
            after = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert after["group_order"] == [*payload["groups"], "group-1"] and after["group_order_version"] == 1
            assert after["tags"] == before["tags"] and after["routes"] == before["routes"]
            assert (await api.put(f"{base}/tag-groups/order", json=payload)).status_code == 409
            assert (await api.put(f"{base}/tag-groups/order", json={"version": 1, "groups": ["food", "food"]})).status_code == 422
            assert (await api.put(f"{base}/tag-groups/order", json={"version": 1, "groups": ["bad group"]})).status_code == 422
            other_org = await organization(api, "组顺序隔离")
            other = f"/api/v1/organizations/{other_org}/distribution"
            assert (await api.get(f"{other}/classification", params={"year": 2027})).json()["group_order"] == []
            assert (await api.put(f"{other}/tag-groups/order", json={"version": 1, "groups": ["home", "food"]})).status_code == 409
            member_id = await register(member, "tag-order-member@example.test")
            db.add(Membership(organization_id=base.split("/")[4], user_id=member_id))
            db.commit()
            assert (await member.put(f"{base}/tag-groups/order", json={"version": 1, "groups": ["home", "food"]})).status_code == 403
            assert (await api.put(f"{base}/tag-groups/order", json={"version": 1, "groups": ["home", "food", "travel"]})).json()["version"] == 2

    asyncio.run(scenario())


def test_move_expense_tag_group_persists_and_preserves_links(context):
    application, db = context

    async def scenario():
        async with client(application) as api, client(application) as member:
            _, base, _, tags, _, _ = await fixture(api)
            tag = tags["餐饮"]
            assert (await api.post(f"{base}/rules", json={"keyword": "餐馆", "tag_id": tag["id"]})).status_code == 201
            before = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            url = f"{base}/tags/{tag['id']}/group"
            payload = {"version": 1, "group_key": "home", "color": "#537d58"}
            moved = await api.put(url, json=payload)
            assert moved.status_code == 200, moved.text
            assert moved.json()["group_key"] == "home" and moved.json()["version"] == 2
            assert moved.json()["color"] == tag["color"]
            after = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            updated = next(entry for entry in after["tags"] if entry["id"] == tag["id"])
            assert updated["group_key"] == "home" and updated["color"] == tag["color"]
            assert updated["name"] == tag["name"]
            assert after["rules"] == before["rules"] and after["routes"] == before["routes"]
            assert (await api.put(url, json=payload)).status_code == 409
            assert (await api.put(url, json={**payload, "version": 2, "group_key": "bad group"})).status_code == 422
            assert (await api.put(url, json={**payload, "version": 2, "color": "red"})).status_code == 422
            other_org = await organization(api, "拖动分组隔离")
            assert (await api.put(f"/api/v1/organizations/{other_org}/distribution/tags/{tag['id']}/group", json={**payload, "version": 2})).status_code == 404
            member_id = await register(member, "tag-drag-member@example.test")
            db.add(Membership(organization_id=base.split("/")[4], user_id=member_id))
            db.commit()
            assert (await member.put(url, json={**payload, "version": 2})).status_code == 403

    asyncio.run(scenario())


def test_expense_tag_group_migration_is_idempotent():
    from sqlalchemy import create_engine, inspect, text
    from app.migrate import migrate_expense_tag_groups

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE expense_tags (id VARCHAR(36) PRIMARY KEY, name VARCHAR(120))"))
        connection.execute(text("INSERT INTO expense_tags (id, name) VALUES ('legacy', 'Existing')"))
    migrate_expense_tag_groups(engine)
    migrate_expense_tag_groups(engine)
    assert "group_key" in {column["name"] for column in inspect(engine).get_columns("expense_tags")}
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id, name, group_key FROM expense_tags")).one() == ("legacy", "Existing", None)
    engine.dispose()


def test_reset_expense_tag_colors_is_atomic_scoped_and_admin_only(context):
    application, db = context

    async def scenario():
        async with client(application) as api, client(application) as member:
            _, base, _, tags, _, _ = await fixture(api)
            payload = {"items": [
                {"id": tags["餐饮"]["id"], "version": 1, "color": "#a95142"},
                {"id": tags["出行"]["id"], "version": 1, "color": "#327c91"},
            ]}
            before = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            stale = {"items": [payload["items"][0], {**payload["items"][1], "version": 99}]}
            assert (await api.put(f"{base}/tags/colors", json=stale)).status_code == 409
            assert (await api.get(f"{base}/classification", params={"year": 2027})).json() == before
            assert (await api.put(f"{base}/tags/colors", json={"items": [payload["items"][0]] * 2})).status_code == 422
            assert (await api.put(f"{base}/tags/colors", json={"items": [{**payload["items"][0], "color": "red"}]})).status_code == 422
            other_org = await organization(api, "颜色隔离")
            other = f"/api/v1/organizations/{other_org}/distribution"
            assert (await api.put(f"{other}/tags/colors", json=payload)).status_code == 404
            member_id = await register(member, "tag-colors-member@example.test")
            db.add(Membership(organization_id=base.split("/")[4], user_id=member_id))
            db.commit()
            assert (await member.put(f"{base}/tags/colors", json=payload)).status_code == 403
            response = await api.put(f"{base}/tags/colors", json=payload)
            assert response.status_code == 200, response.text
            assert response.json() == {"updated": 2}
            after = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            updated = {tag["id"]: tag for tag in after["tags"]}
            for entry in payload["items"]:
                assert updated[entry["id"]]["color"] == entry["color"]
                assert updated[entry["id"]]["version"] == 2
            assert updated[tags["住宿"]["id"]] == tags["住宿"]
            assert after["rules"] == before["rules"] and after["routes"] == before["routes"]

    asyncio.run(scenario())


def test_auto_merge_groups_all_compatible_rules_without_selection(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, base, _, tags, _, _ = await fixture(api)
            entries = [
                ("轻食 SALAD", "餐饮", "contains", True),
                ("沙拉 salad", "餐饮", "contains", True),
                ("早餐", "餐饮", "contains", True),
                ("公交", "出行", "contains", True),
                ("地铁", "出行", "contains", True),
                ("旅馆", "住宿", "equals", True),
                ("旅馆", "住宿", "equals", True),
                ("酒店", "住宿", "equals", True),
                ("a" * 2100, "住宿", "contains", True),
                ("b" * 2100, "住宿", "contains", True),
                ("停用甲", "餐饮", "contains", False),
                ("停用乙", "餐饮", "contains", False),
            ]
            for keyword, tag, mode, enabled in entries:
                response = await api.post(f"{base}/rules", json={"keyword": keyword,
                    "tag_id": tags[tag]["id"], "match": mode, "enabled": enabled})
                assert response.status_code == 201
            for merchant in ["支付-轻食", "沙拉", "早餐", "SALAD", "公交", "地铁", "旅馆", "酒店", "停用甲", "其他"]:
                await expense(api, path, merchant)
            before = (await api.get(base)).json()["items"]
            preview = await api.get(f"{base}/rules/merge-plan")
            assert preview.status_code == 200, preview.text
            plan = preview.json()
            assert plan["before"] == 12 and plan["after"] == 7
            assert len(plan["groups"]) == 4
            applied = await api.post(f"{base}/rules/merge-auto", json={"rules": plan["rules"]})
            assert applied.status_code == 200, applied.text
            assert applied.json() == {"before": 12, "after": 7, "groups": 4, "removed": 5}
            after = (await api.get(base)).json()["items"]
            assert [(row["tags"], row["candidates"]) for row in before] == [(row["tags"], row["candidates"]) for row in after]
            repeated = (await api.get(f"{base}/rules/merge-plan")).json()
            assert repeated["groups"] == [] and repeated["before"] == repeated["after"] == 7
            assert (await api.post(f"{base}/rules/merge-auto", json={"rules": plan["rules"]})).status_code == 409

    asyncio.run(scenario())


def test_auto_merge_splits_long_groups_and_skips_deleted_tags(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            _, base, _, tags, _, _ = await fixture(api)
            for tag, keyword in [("餐饮", "a" * 2100), ("餐饮", "a" * 2100),
                                 ("餐饮", "b" * 2100), ("餐饮", "b" * 2100),
                                 ("住宿", "旅馆"), ("住宿", "酒店")]:
                assert (await api.post(f"{base}/rules", json={"keyword": keyword, "tag_id": tags[tag]["id"]})).status_code == 201
            assert (await api.post(f"{base}/tags/{tags['住宿']['id']}/delete", json={"version": 1})).status_code == 200
            plan = (await api.get(f"{base}/rules/merge-plan")).json()
            assert len(plan["groups"]) == 2
            assert all(group["tag_id"] == tags["餐饮"]["id"] and len(group["keyword"]) == 2100 for group in plan["groups"])
            response = await api.post(f"{base}/rules/merge-auto", json={"rules": plan["rules"]})
            assert response.status_code == 200, response.text
            assert response.json() == {"before": 6, "after": 4, "groups": 2, "removed": 2}
            assert (await api.get(f"{base}/rules/merge-plan")).json()["groups"] == []

    asyncio.run(scenario())


def test_auto_merge_rejects_stale_preview_and_non_admin(context):
    application, db = context

    async def scenario():
        async with client(application) as api, client(application) as member:
            _, base, _, tags, _, _ = await fixture(api)
            for tag in ["餐饮", "出行"]:
                for keyword in ["甲", "乙"]:
                    assert (await api.post(f"{base}/rules", json={"keyword": keyword, "tag_id": tags[tag]["id"]})).status_code == 201
            plan = (await api.get(f"{base}/rules/merge-plan")).json()
            entry = plan["rules"][-1]
            assert (await api.put(f"{base}/rules/{entry['id']}", json={"version": entry["version"], "keyword": "修改", "tag_id": tags["出行"]["id"]})).status_code == 200
            before = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert (await api.post(f"{base}/rules/merge-auto", json={"rules": plan["rules"]})).status_code == 409
            assert (await api.get(f"{base}/classification", params={"year": 2027})).json() == before
            other_org = await organization(api, "另一账本")
            other = f"/api/v1/organizations/{other_org}/distribution"
            assert (await api.post(f"{other}/rules/merge-auto", json={"rules": plan["rules"]})).status_code == 409
            assert (await api.get(f"{other}/rules/merge-plan")).json()["groups"] == []
            member_id = await register(member, "auto-merge-member@example.test")
            db.add(Membership(organization_id=base.split("/")[4], user_id=member_id))
            db.commit()
            assert (await member.get(f"{base}/rules/merge-plan")).status_code == 403
            assert (await member.post(f"{base}/rules/merge-auto", json={"rules": plan["rules"]})).status_code == 403

    asyncio.run(scenario())


def test_merge_selected_rules_preserves_matches_and_rejects_stale_changes(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            path, base, _, tags, _, _ = await fixture(api)
            selected = []
            for keyword in ["轻食 SALAD", "沙拉 salad"]:
                response = await api.post(f"{base}/rules", json={"keyword": keyword, "tag_id": tags["餐饮"]["id"]})
                assert response.status_code == 201
                selected.append(response.json())
            for merchant in ["支付-轻食", "沙拉", "SALAD", "其他"]:
                await expense(api, path, merchant)
            before = (await api.get(base)).json()["items"]
            payload = {"rules": selected}
            stale = {"rules": [selected[0], {**selected[1], "version": 99}]}
            assert (await api.post(f"{base}/rules/merge", json=stale)).status_code == 409
            config = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert len(config["rules"]) == 2 and all(rule["version"] == 1 for rule in config["rules"])
            result = await api.post(f"{base}/rules/merge", json=payload)
            assert result.status_code == 200, result.text
            assert result.json()["merged"] == 2
            config = (await api.get(f"{base}/classification", params={"year": 2027})).json()
            assert len(config["rules"]) == 1
            assert config["rules"][0]["keyword"] == "轻食 SALAD 沙拉"
            after = (await api.get(base)).json()["items"]
            assert [(row["tags"], row["candidates"], row["state"]) for row in before] == [
                (row["tags"], row["candidates"], row["state"]) for row in after
            ]
            assert (await api.post(f"{base}/rules/merge", json=payload)).status_code in {404, 409}

    asyncio.run(scenario())


def test_merge_rules_rejects_incompatible_rules_and_foreign_ids(context):
    application, db = context

    async def scenario():
        async with client(application) as api, client(application) as member:
            _, base, _, tags, _, _ = await fixture(api)
            async def rule(keyword, **extra):
                response = await api.post(f"{base}/rules", json={"keyword": keyword, "tag_id": tags["餐饮"]["id"], **extra})
                assert response.status_code == 201
                return response.json()
            first = await rule("轻食")
            for other in [await rule("沙拉", tag_id=tags["出行"]["id"]),
                          await rule("沙拉", enabled=False), await rule("沙拉", match="equals"),
                          await rule("a" * 4000)]:
                assert (await api.post(f"{base}/rules/merge", json={"rules": [first, other]})).status_code == 422
            exact = await rule("轻食", match="equals")
            different = await rule("沙拉", match="equals")
            assert (await api.post(f"{base}/rules/merge", json={"rules": [exact, different]})).status_code == 422
            duplicate = await rule("轻食", match="equals")
            assert (await api.post(f"{base}/rules/merge", json={"rules": [exact, duplicate]})).status_code == 200
            assert (await api.post(f"{base}/rules/merge", json={"rules": [first, first]})).status_code == 422
            foreign = await organization(api, "其他账本")
            assert (await api.post(f"/api/v1/organizations/{foreign}/distribution/rules/merge", json={"rules": [first, different]})).status_code == 404
            member_id = await register(member, "merge-member@example.test")
            db.add(Membership(organization_id=base.split("/")[4], user_id=member_id))
            db.commit()
            assert (await member.post(f"{base}/rules/merge", json={"rules": [first, different]})).status_code == 403

    asyncio.run(scenario())


def test_rule_keyword_length_migration_is_dialect_scoped_and_repeat_safe():
    from unittest.mock import MagicMock, patch
    from sqlalchemy import String
    from app.migrate import migrate_rule_keyword_length

    engine = MagicMock()
    engine.dialect.name = "sqlite"
    with patch("app.migrate.inspect") as inspector:
        migrate_rule_keyword_length(engine)
        inspector.assert_not_called()
        engine.begin.assert_not_called()
        engine.dialect.name = "postgresql"
        inspector.return_value.get_columns.return_value = [{"name": "keyword", "type": String(160)}]
        migrate_rule_keyword_length(engine)
        statement = engine.begin.return_value.__enter__.return_value.execute.call_args.args[0]
        assert str(statement) == "ALTER TABLE merchant_tag_rules ALTER COLUMN keyword TYPE VARCHAR(4000)"
        engine.reset_mock()
        inspector.return_value.get_columns.return_value = [{"name": "keyword", "type": String(4000)}]
        migrate_rule_keyword_length(engine)
        engine.begin.assert_not_called()
        inspector.return_value.get_columns.return_value = [{"name": "keyword", "type": String()}]
        migrate_rule_keyword_length(engine)
        engine.begin.assert_not_called()


def test_rule_keyword_4000_limit_and_merge_past_160(context):
    application, _ = context

    async def scenario():
        async with client(application) as api:
            _, base, _, tags, _, _ = await fixture(api)
            tag_id = tags["餐饮"]["id"]
            for keyword in ["a" * 160, "b" * 23]:
                assert (await api.post(f"{base}/rules", json={"keyword": keyword, "tag_id": tag_id})).status_code == 201
            plan = (await api.get(f"{base}/rules/merge-plan")).json()
            assert len(plan["groups"]) == 1
            assert len(plan["groups"][0]["keyword"]) == 184
            assert (await api.post(f"{base}/rules/merge-auto", json={"rules": plan["rules"]})).status_code == 200
            created = await api.post(f"{base}/rules", json={"keyword": "c" * 4000, "tag_id": tag_id})
            assert created.status_code == 201, created.text
            rule = created.json()
            update = {"version": rule["version"], "keyword": "d" * 4000, "tag_id": tag_id}
            assert (await api.put(f"{base}/rules/{rule['id']}", json=update)).status_code == 200
            assert (await api.post(f"{base}/rules", json={"keyword": "x" * 4001, "tag_id": tag_id})).status_code == 422
            assert (await api.put(f"{base}/rules/{rule['id']}", json={**update, "version": 2, "keyword": "x" * 4001})).status_code == 422
            bundle = {"format": "merchant-rules", "version": 1,
                      "tags": [{"name": "餐饮", "color": "#416d5c"}],
                      "rules": [{"keyword": "e" * 4000, "tag_name": "餐饮", "match": "contains", "enabled": True}]}
            assert (await api.post(f"{base}/classification/import", json=bundle)).status_code == 200
            exported = (await api.get(f"{base}/classification/export")).json()
            assert any(entry["keyword"] == "e" * 4000 for entry in exported["rules"])
            bundle["rules"][0]["keyword"] = "x" * 4001
            assert (await api.post(f"{base}/classification/import", json=bundle)).status_code == 422

    asyncio.run(scenario())


def test_rule_versions_enablement_literal_matches_and_candidate_scope(context):
    application, _ = context
    async def scenario():
        async with client(application) as api:
            path, base, budget, tags, life, travel = await fixture(api)
            rule = await api.post(f"{base}/rules", json={"keyword": "商户%_", "tag_id": tags["出行"]["id"]})
            assert rule.status_code == 201
            rule_id = rule.json()["id"]
            matched = await expense(api, path, "支付-商户%_")
            await expense(api, path, "支付-商户XX")
            old = await expense(api, path, "商户%_", occurred_on="2026-03-01")
            foreign_currency = await expense(api, path, "商户%_", currency="USD")
            rows = {row["consumption"]["id"]: row for row in (await api.get(base)).json()["items"]}
            assert len(rows[matched["id"]]["candidates"]) == 1
            assert rows[old["id"]]["tags"] and not rows[old["id"]]["candidates"]
            assert rows[foreign_currency["id"]]["tags"] and not rows[foreign_currency["id"]]["candidates"]
            assert (await api.get(base, params={"tag_id": tags["出行"]["id"]})).json()["total"] == 3
            payload = {"version": 1, "keyword": "商户%_", "tag_id": tags["出行"]["id"], "enabled": False}
            assert (await api.put(f"{base}/rules/{rule_id}", json=payload)).status_code == 200
            assert all(not row["tags"] for row in (await api.get(base)).json()["items"])
            assert (await api.put(f"{base}/rules/{rule_id}", json=payload)).status_code == 409
            assert (await api.put(f"{base}/rules/{rule_id}", json={**payload, "version": 2, "enabled": True})).status_code == 200
            correction = await api.post(f"{path}/{budget['id']}/corrections/{travel['id']}", json={"version": budget["version"], "name": "旅游", "amount": "2000", "active": False, "confirmed": True, "reason": "停用"})
            assert correction.status_code == 200
            assert all(not row["candidates"] for row in (await api.get(base)).json()["items"])
            assert (await api.post(f"{base}/rules/{rule_id}/delete", json={"version": 3})).status_code == 200
            assert all(not row["tags"] for row in (await api.get(base)).json()["items"])
    asyncio.run(scenario())


def test_space_separated_keywords_match_any_token(context):
    application, _ = context
    async def scenario():
        async with client(application) as api:
            path, base, budget, tags, life, travel = await fixture(api)
            first = await expense(api, path, "京东支付-轻食")
            second = await expense(api, path, "沙拉")
            other = await expense(api, path, "其他商户")
            rule = await api.post(f"{base}/rules", json={"keyword": "  轻食   沙拉\tSALAD  ", "tag_id": tags["餐饮"]["id"]})
            assert rule.status_code == 201
            rows = {row["consumption"]["id"]: row for row in (await api.get(base)).json()["items"]}
            assert rows[first["id"]]["tags"] and rows[second["id"]]["tags"]
            assert not rows[other["id"]]["tags"]
            assert (await api.put(f"{base}/rules/{rule.json()['id']}", json={"version": 1, "keyword": "轻食 沙拉 SALAD", "match": "equals", "tag_id": tags["餐饮"]["id"]})).status_code == 200
            exact = await expense(api, path, "salad")
            full = await expense(api, path, "轻食 沙拉 SALAD")
            rows = {row["consumption"]["id"]: row for row in (await api.get(base)).json()["items"]}
            assert not rows[first["id"]]["tags"]
            assert rows[second["id"]]["tags"] and rows[exact["id"]]["tags"]
            assert rows[full["id"]]["tags"]
    asyncio.run(scenario())


def test_auto_distribution_unique_only_and_repeat_safe(context):
    application, db = context
    async def scenario():
        async with client(application) as api:
            path, base, budget, tags, life, travel = await fixture(api)
            for keyword, tag in [("餐馆", "餐饮"), ("酒店", "住宿")]:
                assert (await api.post(f"{base}/rules", json={"keyword": keyword, "tag_id": tags[tag]["id"]})).status_code == 201
            unique = await expense(api, path, "酒店")
            await expense(api, path, "餐馆")
            await expense(api, path, "未知商户")
            await expense(api, path, "酒店", occurred_on="2026-01-01")
            assert (await api.post(f"{base}/auto?year=2027")).json() == {"assigned": 1, "ambiguous": 1, "unmatched": 1, "read_only": 0}
            assert db.get(Distribution, unique["id"]).item_id == travel["id"]
            record = await api.get(f"{base}/record/{unique['id']}")
            assert record.status_code == 200
            assert record.json()["item_id"] == travel["id"]
            assert record.json()["candidates"][0]["item_id"] == travel["id"]
            assert (await api.get(f"{base}/record/missing")).status_code == 404
            assert (await api.post(f"{base}/auto?year=2027")).json() == {"assigned": 0, "ambiguous": 1, "unmatched": 1, "read_only": 0}
            assert (await api.post(f"{base}/auto?year=1999")).status_code == 422
    asyncio.run(scenario())


def test_analysis_groups_refunds_with_original_before_pagination(context):
    application, db = context
    async def scenario():
        async with client(application) as api:
            path, base, budget, tags, life, travel = await fixture(api)
            original = await expense(api, path, "原消费")
            refund = await expense(api, path, "退款", kind="refund", amount="5", occurred_on="2027-03-02")
            fact = db.get(Consumption, original["id"])
            refund_fact = db.get(Consumption, refund["id"])
            refund_fact.accounting_on = fact.accounting_on
            db.add(RefundLink(refund_id=refund["id"], original_id=original["id"], organization_id=fact.organization_id))
            db.commit()
            response = await api.get(path.replace("/budgets", "/analysis/consumptions"), params={"year": 2027, "currency": "CNY", "group_refunds": True, "limit": 1})
            assert response.status_code == 200, response.text
            data = response.json()
            assert data["total"] == 1
            assert data["items"][0]["id"] == original["id"]
            assert data["items"][0]["refunds"][0]["id"] == refund["id"]
            assert float(data["items"][0]["net_amount"]) == 15
            labels = await api.put(f"{base}/labels", json={"items": [{"consumption_id": original["id"], "version": 1, "tag_ids": [tags["餐饮"]["id"]]}]})
            assert labels.status_code == 200
            url = path.replace("/budgets", "/analysis/consumptions")
            for tag_id, total in [(tags["餐饮"]["id"], 1), (tags["出行"]["id"], 0), ("__untagged__", 0)]:
                filtered = await api.get(url, params={"year": 2027, "group_refunds": True, "expense_tag_id": tag_id, "limit": 1})
                assert filtered.status_code == 200
                assert filtered.json()["total"] == total
                if total:
                    assert len(filtered.json()["items"][0]["refunds"]) == 1
                    assert filtered.json()["items"][0]["tags"][0]["name"] == "餐饮"
            assert (await api.get(url, params={"year": 2027, "expense_tag_id": "missing"})).status_code == 404
    asyncio.run(scenario())


def test_edit_consumption_saves_tags_atomically(context):
    application, db = context
    async def scenario():
        async with client(application) as api:
            path, base, budget, tags, life, travel = await fixture(api)
            fact = await expense(api, path, "原商户")
            url = path.replace("/budgets", "/consumptions") + "/" + fact["id"]
            payload = {"version": 1, "amount": "25", "occurred_on": "2027-03-01", "merchant": "新商户", "tag_ids": [tags["餐饮"]["id"], tags["住宿"]["id"]]}
            assert (await api.put(url, json=payload)).status_code == 200
            row = (await api.get(f"{base}/record/{fact['id']}")).json()
            assert row["consumption"]["merchant"] == "新商户"
            assert len(row["tags"]) == 2 and row["tag_source"] == "manual"
            assert (await api.put(url, json={**payload, "merchant": "不能保存", "tag_ids": []})).status_code == 409
            row = (await api.get(f"{base}/record/{fact['id']}")).json()
            assert len(row["tags"]) == 2 and row["consumption"]["merchant"] == "新商户"
            assert (await api.put(url, json={**payload, "version": 2, "tag_ids": ["missing"]})).status_code == 422
            assert (await api.put(url, json={**payload, "version": 2, "tag_ids": []})).status_code == 200
            assert not (await api.get(f"{base}/record/{fact['id']}")).json()["tags"]
    asyncio.run(scenario())


def test_record_from_budget_assigns_atomically(context):
    application, db = context
    async def scenario():
        async with client(application) as api:
            path, base, budget, tags, life, travel = await fixture(api)
            target = {"budget_id": budget["id"], "budget_version": budget["version"], "item_id": life["id"]}
            payload = {"amount": "100", "occurred_on": "2027-02-01", "merchant": "预算记账", "budget_target": target}
            url = path.replace("/budgets", "/consumptions")
            result = await api.post(url, json=payload)
            assert result.status_code == 201, result.text
            fact = result.json()
            assert db.get(Distribution, fact["id"]).item_id == life["id"]
            before = len(list(db.scalars(select(Consumption))))
            for changes in [{"budget_version": budget["version"] + 1}, {"item_id": "missing"}]:
                failed = await api.post(url, json={**payload, "budget_target": {**target, **changes}})
                assert failed.status_code in [404, 409]
                assert len(list(db.scalars(select(Consumption)))) == before
            failed = await api.post(url, json={**payload, "occurred_on": "2026-02-01"})
            assert failed.status_code == 422
            assert len(list(db.scalars(select(Consumption)))) == before
    asyncio.run(scenario())
