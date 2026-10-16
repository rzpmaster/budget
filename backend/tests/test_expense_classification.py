import asyncio

from sqlalchemy import select

from app.consumption.models import Consumption
from app.consumption.refunds import RefundLink
from app.distribution.models import Distribution
from app.distribution.classification import BudgetExpenseTag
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
