import asyncio
import json
from datetime import date
from decimal import Decimal
from sqlalchemy import select
from test_core_flow import context, client, organization, register
from app.consumption.models import Consumption


def test_composed_filters_scope_types_and_pagination(context):
    application, db = context
    async def scenario():
        async with client(application) as owner:
            user_id = await register(owner)
            org = await organization(owner)
            other_org = await organization(owner)
            for organization_id, day, source, description, amount in [
                (org, "2026-04-01", "mail", "午餐", "20"),
                (org, "2026-04-02", "manual", "午餐", "30"),
                (org, "2026-05-01", "mail", "交通", "80"),
                (org, "2026-04-03", "mail", "", "10"),
                (other_org, "2026-04-01", "mail", "午餐", "20"),
                (org, "2025-04-01", "mail", "午餐", "20")]:
                day = date.fromisoformat(day)
                db.add(Consumption(organization_id=organization_id, created_by=user_id, occurred_on=day, accounting_on=day, amount=Decimal(amount), currency="CNY", kind="expense", source=source, description=description, merchant="Test%Shop", status="confirmed"))
            db.commit()
            base = f"/api/v1/organizations/{org}/consumptions"
            def clause(field, operator, value=""):
                return dict(field=field, operator=operator, value=value)
            async def query(clauses, mode="all", **extra):
                return await owner.get(base, params={"year":2026, "paginated":"true", "filters":json.dumps(dict(mode=mode, clauses=clauses)), **extra})
            response = await query([clause("occurred_on","gte","2026-04-01"), clause("occurred_on","lte","2026-04-30"), clause("source","eq","mail"), clause("description","contains","午餐")])
            assert response.status_code == 200
            assert response.json()["total"] == 1
            assert response.json()["items"][0]["amount"] == "20.0000"
            response = await query([clause("source","eq","manual"),clause("amount","gte","80")], mode="any", limit=1)
            assert response.json()["total"] == 2 and len(response.json()["items"]) == 1
            assert (await query([clause("description","empty")])).json()["total"] == 1
            assert (await query([clause("merchant","contains","%")])).json()["total"] == 4
            assert (await query([clause("merchant","contains","' OR 1=1 --")])).json()["total"] == 0
            assert (await query([clause("occurred_on", "month_eq", "2026-04")])).json()["total"] == 3
            assert (await query([clause("occurred_on", "month_eq", "2026-13")])).status_code == 422
            assert (await query([clause("occurred_on", "month_eq", "2026-4")])).status_code == 422
            mixed = [clause("source", "eq", "manual"), {**clause("source", "eq", "mail"), "connector":"or"}, {**clause("occurred_on", "month_eq", "2026-04"), "connector":"and"}]
            assert (await query(mixed)).json()["total"] == 3
            assert (await query([clause("occurred_on", "lt", "2026-04-02")])).json()["total"] == 1
            assert (await query([clause("occurred_on", "gt", "2026-04-03")])).json()["total"] == 1
            for invalid in [clause("source","gt","mail"),clause("amount","gte","NaN"),clause("occurred_on","eq","2026-02-30"),clause("source","eq","other"),clause("organization_id","eq",other_org)]:
                assert (await query([invalid])).status_code == 422
            assert (await owner.get(base,params={"filters":"{broken"})).status_code == 422
    asyncio.run(scenario())


def test_has_refund_filters_original_expenses_and_ignores_deleted_refunds(context):
    from app.consumption.refunds import RefundLink
    from app.core.database import utc_now
    application, db = context
    async def scenario():
        async with client(application) as owner:
            user_id = await register(owner)
            org = await organization(owner)
            ids = []
            for index, refund_amount in enumerate(["5", "20", "10", None]):
                original = Consumption(organization_id=org, created_by=user_id, occurred_on=date(2026,1,1), accounting_on=date(2026,1,1), amount=Decimal("20"), currency="CNY", kind="expense", source="manual", status="confirmed")
                db.add(original)
                db.flush()
                ids.append(original.id)
                if refund_amount:
                    refund = Consumption(organization_id=org, created_by=user_id, occurred_on=date(2026,1,2), accounting_on=date(2026,1,1), amount=Decimal(refund_amount), currency="CNY", kind="refund", source="mail", status="confirmed", deleted_at=utc_now() if index == 2 else None)
                    db.add(refund)
                    db.flush()
                    db.add(RefundLink(organization_id=org, original_id=original.id, refund_id=refund.id))
            db.commit()
            path = f"/api/v1/organizations/{org}/consumptions"
            for operator, expected in [("eq", set(ids[:2])), ("ne", set(ids[2:]))]:
                filters = json.dumps({"clauses":[{"field":"kind", "operator":operator, "value":"has_refund"}]})
                response = await owner.get(path, params={"filters":filters,"paginated":"true","year":2026})
                assert response.status_code == 200
                assert response.json()["total"] == 2
                assert {row["id"] for row in response.json()["items"]} == expected
    asyncio.run(scenario())
