import asyncio
from datetime import time
from email.message import EmailMessage

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from test_core_flow import context, client, organization, register
from app.consumption.models import Consumption
from app.consumption.parsers import bank_time


@pytest.mark.parametrize(("raw", "expected"), [("18:03", "18:03:00"), ("00:00:00", "00:00:00"), ("25:00:00", None), ("", None), ("18:00:00+08:00", None)])
def test_bank_time_validation(raw, expected):
    assert bank_time(raw) == expected


def test_time_survives_distribution_and_edits(context):
    application, _ = context
    async def scenario():
        async with client(application) as owner:
            await register(owner)
            org = await organization(owner)
            base = f"/api/v1/organizations/{org}"
            payload = {"amount": "12.34", "occurred_on": "2026-10-19", "occurred_time": "18:03:29"}
            response = await owner.post(base + "/consumptions", json=payload)
            assert response.status_code == 201
            item = response.json()
            assert item["occurred_time"] == "18:03:29"
            queue = await owner.get(base + "/distribution?year=2026")
            assert queue.status_code == 200
            assert queue.json()["items"][0]["consumption"]["occurred_time"] == "18:03:29"
            payload.pop("occurred_time")
            response = await owner.put(base + f"/consumptions/{item['id']}", json={**payload, "version": 1})
            assert response.status_code == 200
            assert response.json()["occurred_time"] == "18:03:29"
            response = await owner.put(base + f"/consumptions/{item['id']}", json={**payload, "version": 2, "occurred_time": None})
            assert response.status_code == 200
            assert response.json()["occurred_time"] is None
            response = await owner.post(base + "/consumptions", json={**payload, "occurred_time": "25:00:00"})
            assert response.status_code == 422
    asyncio.run(scenario())


def test_import_and_backfill_source_time(context):
    from app.consumption.mailbox import cipher
    from app.consumption.mailbox_jobs import MailboxMessage
    from app.consumption.mail_parsing import parse_cached
    from app.migrate import backfill_consumption_time

    application, db = context
    async def scenario():
        async with client(application) as owner:
            await register(owner)
            org = await organization(owner)
            message = EmailMessage()
            message["Subject"] = "招商银行消费提醒"
            message.set_content("<table><tr><td>交易日期</td><td>时间</td><td>币别</td><td>商户名称</td><td>交易金额</td></tr><tr><td>20261019</td><td>18:03:29</td><td>人民币</td><td>测试商户</td><td>12.34</td></tr></table>", subtype="html")
            mail = MailboxMessage(organization_id=org, mailbox_email="test@example.test", uid_validity="1", uid="1", encrypted_source=cipher().encrypt(message.as_bytes()).decode())
            db.add(mail)
            db.commit()
            parse_cached(mail.id, lambda: Session(db.bind))
            db.expire_all()
            item = db.scalar(select(Consumption).where(Consumption.organization_id == org))
            assert item is not None
            assert item.occurred_time == time(18, 3, 29)
            item.occurred_time = None
            db.commit()
            backfill_consumption_time(db)
            assert item.occurred_time == time(18, 3, 29)
            # Do not restore the old source time after the user changes the date.
            from datetime import date
            item.occurred_time = None
            item.occurred_on = date(2026, 10, 20)
            db.commit()
            backfill_consumption_time(db)
            assert item.occurred_time is None
    asyncio.run(scenario())
