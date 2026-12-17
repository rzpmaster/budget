import asyncio
import json
from datetime import date
from decimal import Decimal
from email.message import EmailMessage

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_core_flow import client, organization, register
from test_core_flow import context as shared_context

from app.consumption import mail_parsing as service
from app.consumption.mailbox import cipher
from app.consumption.mailbox_jobs import MailboxMessage
from app.consumption.models import Consumption
from app.consumption.parsers import parse_message
from app.identity.models import Membership


@pytest.fixture(name="context")
def parsing_context(monkeypatch):
    yield from shared_context.__wrapped__(monkeypatch)


def statement_mail(rows=None, month=True, charset="utf-8"):
    # Synthetic fixture matching CMB's separate header/data table layout; no personal data.
    rows = rows or [("1230", "0101", "Test shop", "¥ 12.34", "1234", "12.34", "CN"),
                    ("0102", "0102", "退货 Test shop", "¥ -5.00", "1234", "-5.00", "CN"),
                    ("0103", "0103", "自动还款", "¥ -100.00", "1234", "-100.00", "CN"),
                    ("0104", "0104", "分期本期", "¥ 10.00", "1234", "10.00", "CN")]
    header = ["交易日", "记账日", "交易摘要", "人民币金额", "卡号末四位", "交易地金额", "交易地"]
    html = "<html>招商银行 " + ("2027年01月信用卡账单 2026/12/06 到 2027/01/05" if month else "")
    for cells in [header, *rows]:
        html += "<table><tbody><tr><td></td>" + "".join(f"<td>{value}</td>" for value in cells) + "</tr></tbody></table>"
    message = EmailMessage()
    message["Subject"] = "招商银行信用卡电子账单"
    message["From"] = "bank@example.test"
    message.set_content(html + "</html>", subtype="html", charset=charset)
    return message.as_bytes()


def test_cmb_parser_separate_tables_dates_types_and_encoding():
    parsed = parse_message(statement_mail(charset="gb18030"))
    assert parsed.parser == "cmb_html_statement" and parsed.version == "1.2.0"
    assert parsed.reason == "review_required" and len(parsed.transactions) == 4
    expense, refund, repayment, installment = parsed.transactions
    assert expense["occurred_on"] == "2026-12-30" and expense["posted_on"] == "2027-01-01"
    assert expense["amount"] == "12.34" and expense["currency"] == "CNY"
    assert refund["kind"] == "refund" and refund["amount"] == "5.00"
    assert "original_consumption_required" in refund["issues"]
    assert repayment["kind"] == "repayment"
    assert installment["amount"] == "10.00"  # Only this period's posted installment.


def test_missing_year_bad_fields_and_unsupported_attachment_remain_reviewable():
    result = parse_message(statement_mail(month=False))
    assert all(row["occurred_on"] is None for row in result.transactions)
    assert all("ambiguous_date" in row["issues"] for row in result.transactions)
    invalid = parse_message(statement_mail(rows=[("0132", "0102", "Test", "not money", "????", "", "")]))
    assert "invalid_amount" in invalid.transactions[0]["issues"]
    assert "ambiguous_date" in invalid.transactions[0]["issues"]
    message = EmailMessage()
    message["Subject"] = "招商银行信用卡电子盖章账单"
    message.set_content("请查收附件")
    message.add_attachment(b"%PDF encrypted sample", maintype="application", subtype="octet-stream", filename="statement.pdf")
    assert parse_message(message.as_bytes()).reason == "pdf_text_unrecognized"
    assert parse_message(b"Subject: Unrelated\r\n\r\nhello").reason == "unsupported_bank"


def test_parse_and_review_api_is_idempotent_private_and_explicit(context, monkeypatch):
    application, db = context
    factory = lambda: Session(db.bind)
    monkeypatch.setattr(service, "auto_confirm_pending", lambda *args: None)
    original_parse = service.parse_pending
    monkeypatch.setattr(service, "parse_pending", lambda org: original_parse(org, factory))

    async def scenario():
        async with client(application) as owner, client(application) as member, client(application) as stranger:
            await register(owner)
            org = await organization(owner)
            member_id = await register(member, "parse-member@example.test")
            await register(stranger, "parse-stranger@example.test")
            other_org = await organization(stranger)
            db.add(Membership(organization_id=org, user_id=member_id))
            mail = MailboxMessage(organization_id=org, mailbox_email="123@qq.com", uid_validity="1", uid="1",
                                  encrypted_source=cipher().encrypt(statement_mail()).decode())
            db.add(mail)
            db.commit()
            path = f"/api/v1/organizations/{org}/mailbox"
            assert (await member.post(path + "/parse")).status_code == 403
            assert (await stranger.get(path + "/statements")).status_code == 403
            assert (await owner.post(path + "/parse")).json()["queued"] == 1
            db.expire_all()
            statements = (await owner.get(path + "/statements")).json()
            assert len(statements) == 1 and statements[0]["parser_version"] == "1.2.0"
            assert statements[0]["total"] == 4 and statements[0]["pending"] == 3
            assert statements[0]["non_consumption"] == 1 and statements[0]["card_tails"] == ["1234"]
            assert statements[0]["start_date"] == "2026-12-30"
            summary = (await owner.get(path + "/review-summary")).json()
            assert summary["pending"] == 3 and summary["non_consumption"] == 1
            assert (await member.get(path + "/review-summary")).status_code == 403
            statement_id = statements[0]["id"]
            assert (await stranger.get(f"/api/v1/organizations/{other_org}/mailbox/statements/{statement_id}/transactions")).status_code == 404
            rows = (await owner.get(path + f"/statements/{statement_id}/transactions")).json()
            assert len(rows) == 4 and rows[2]["status"] == "non_consumption"
            pending_rows = (await owner.get(path + f"/statements/{statement_id}/transactions?status=pending&limit=2&offset=1")).json()
            assert len(pending_rows) == 2 and all(row["status"] == "pending" for row in pending_rows)
            assert pending_rows[0]["id"] == rows[1]["id"]
            assert all(row["account_id"] is None for row in rows)
            assert db.scalar(select(func.count()).select_from(Consumption)) == 0
            assert (await owner.post(path + "/parse")).json()["queued"] == 0
            assert db.scalar(select(func.count()).select_from(service.StatementTransaction)) == 4
            review = path + "/transactions/" + rows[0]["id"] + "/review"
            confirmed = await owner.post(review, json={"version": 1, "action": "confirm"})
            assert confirmed.status_code == 200, confirmed.text
            assert confirmed.json()["status"] == "confirmed"
            assert (await owner.post(review, json={"version": 1, "action": "confirm"})).status_code == 409
            refund_review = path + "/transactions/" + rows[1]["id"] + "/review"
            assert (await owner.post(refund_review, json={"version": 1, "action": "confirm"})).status_code == 422
            refund = await owner.post(refund_review, json={"version": 1, "action": "confirm", "original_consumption_id": confirmed.json()["consumption_id"]})
            assert refund.status_code == 200, refund.text
            item = db.get(Consumption, refund.json()["consumption_id"])
            assert item.accounting_on == date(2026, 12, 30) and item.occurred_on == date(2027, 1, 2)
            assert item.amount == Decimal(5) and item.source == "mail"
            assert (await owner.post(path + "/transactions/" + rows[2]["id"] + "/review", json={"version": 1, "action": "confirm"})).status_code == 409
            assert (await owner.post(path + "/transactions/" + rows[3]["id"] + "/review", json={"version": 1, "action": "ignore"})).status_code == 200
            assert (await owner.get(path + "/messages")).json()[0]["status"] == "parsed"
            # Different message UID containing the same rows is retained and flagged, never silently discarded.
            duplicate_mail = MailboxMessage(organization_id=org, mailbox_email="123@qq.com", uid_validity="2", uid="1",
                encrypted_source=cipher().encrypt(statement_mail()).decode())
            db.add(duplicate_mail)
            db.commit()
            assert (await owner.post(path + "/parse")).status_code == 202
            db.expire_all()
            duplicate_statement = db.scalar(select(service.MailStatement).where(service.MailStatement.message_id == duplicate_mail.id))
            duplicate_row = db.scalar(select(service.StatementTransaction).where(service.StatementTransaction.statement_id == duplicate_statement.id, service.StatementTransaction.position == 0))
            assert "possible_duplicate" in json.loads(duplicate_row.candidate_json)["issues"]
            assert (await owner.post(path + "/transactions/" + duplicate_row.id + "/review", json={"version": 1, "action": "confirm"})).status_code == 409
            assert db.scalar(select(func.count()).select_from(Consumption)) == 2

    asyncio.run(scenario())


def test_refund_matches_rank_explain_and_never_confirm(context):
    from app.consumption.refund_matching import merchant_key, suggestions
    assert merchant_key("支付宝-测试商店（退款）") == merchant_key("财付通-测试商店")
    assert merchant_key("支付宝") == ""
    application, db = context

    async def scenario():
        async with client(application) as owner, client(application) as member:
            user_id = await register(owner)
            org = await organization(owner)
            member_id = await register(member, "match-member@example.test")
            db.add(Membership(organization_id=org, user_id=member_id))
            message = MailboxMessage(organization_id=org, mailbox_email="123@qq.com", uid_validity="1", uid="1",
                encrypted_source=cipher().encrypt(statement_mail()).decode())
            db.add(message)
            db.commit()
            service.parse_cached(message.id, lambda: Session(db.bind))
            db.expire_all()
            refund = db.scalar(select(service.StatementTransaction).where(service.StatementTransaction.status == "pending"))
            path = f"/api/v1/organizations/{org}/mailbox/transactions/{refund.id}/refund-matches"
            assert (await member.get(path)).status_code == 403
            other_org = await organization(member)
            assert (await member.get(path.replace(org, other_org))).status_code == 404
            partial = (await owner.get(path)).json()
            assert partial["recommended_id"] is None and len(partial["matches"]) == 1
            assert "partial_refund" in partial["matches"][0]["reasons"]
            exact = (await owner.get(path + "?amount=12.34")).json()
            assert exact["recommended_id"] == exact["matches"][0]["consumption"]["id"]
            assert exact["matches"][0]["days"] == 3
            assert "merchant_exact" in exact["matches"][0]["reasons"]
            assert (await owner.get(path + "?amount=0")).status_code == 422
            assert (await owner.get(path + "?merchant=Unrelated")).json()["matches"] == []
            assert db.scalar(select(func.count()).select_from(Consumption)) == 2
            assert db.get(service.StatementTransaction, refund.id).status == "pending"
            # A similarly dated equal-amount expense makes the choice ambiguous.
            for merchant, day, currency, amount, organization_id in [
                ("Test shop", date(2026, 12, 29), "CNY", "12.34", org),
                ("Test shop", date(2027, 1, 3), "CNY", "12.34", org),
                ("Test shop", date(2026, 12, 30), "USD", "12.34", org),
                ("Test shop", date(2026, 12, 30), "CNY", "1", org),
            ]:
                db.add(Consumption(organization_id=organization_id, created_by=user_id, occurred_on=day,
                    accounting_on=day, currency=currency, amount=Decimal(amount), kind="expense", merchant=merchant))
            db.commit()
            ambiguous = (await owner.get(path + "?amount=12.34")).json()
            assert ambiguous["recommended_id"] is None and ambiguous["ambiguous"]
            assert len(ambiguous["matches"]) == 2
            assert ambiguous["matches"][0]["days"] < ambiguous["matches"][1]["days"]
            # A partially refunded expense cannot be matched above its remaining balance.
            original = ambiguous["matches"][0]["consumption"]["id"]
            reviewed = await owner.post(path.replace("/refund-matches", "/review"), json={
                "version": 1, "action": "confirm", "original_consumption_id": original})
            assert reviewed.status_code == 200
            options = suggestions(db, org, Decimal("12.34"), "CNY", date(2027, 1, 2), "Test shop")
            assert original not in [match["consumption"].id for match in options["matches"]]
            assert db.get(service.StatementTransaction, refund.id).status == "confirmed"
            assert db.scalar(select(func.count()).select_from(Consumption).where(Consumption.kind == "refund")) == 1

    asyncio.run(scenario())


def test_bad_cipher_is_diagnostic_not_a_crash(context):
    application, db = context
    async def setup():
        async with client(application) as owner:
            await register(owner)
            return await organization(owner)
    org = asyncio.run(setup())
    message = MailboxMessage(organization_id=org, mailbox_email="123@qq.com", uid_validity="1", uid="1", encrypted_source="invalid")
    db.add(message)
    db.commit()
    service.parse_cached(message.id, lambda: Session(db.bind))
    db.expire_all()
    assert db.get(MailboxMessage, message.id).status == "unsupported"
    assert db.scalar(select(service.MailStatement)).reason == "decryption_failed"


def test_automatic_expenses_and_linked_partial_full_refunds(context):
    from app.budget.models import AnnualBudget, BudgetItem
    from app.distribution.models import Distribution
    application, db = context
    factory = lambda: Session(db.bind)

    async def scenario():
        async with client(application) as owner:
            user_id = await register(owner)
            org = await organization(owner)
            path = f"/api/v1/organizations/{org}"
            message = MailboxMessage(organization_id=org, mailbox_email="123@qq.com", uid_validity="1", uid="1",
                encrypted_source=cipher().encrypt(statement_mail()).decode())
            db.add(message)
            db.commit()
            service.parse_cached(message.id, factory)
            db.expire_all()
            rows = list(db.scalars(select(service.StatementTransaction).order_by(service.StatementTransaction.position)))
            assert [row.status for row in rows] == ["confirmed", "pending", "non_consumption", "confirmed"]
            assert all(row.account_id is None for row in rows)
            assert db.scalar(select(func.count()).select_from(Consumption)) == 2
            service.auto_confirm_pending(org, factory)
            assert db.scalar(select(func.count()).select_from(Consumption)) == 2
            original_id = rows[0].consumption_id
            budget = AnnualBudget(organization_id=org, created_by=user_id, year=2026,
                                  name="Test", currency="CNY", status="locked")
            db.add(budget)
            db.flush()
            item = BudgetItem(budget_id=budget.id, name="Test item", amount=100)
            db.add(item)
            db.flush()
            db.add(Distribution(consumption_id=original_id, organization_id=org, budget_id=budget.id,
                                item_id=item.id, state="project", assigned_by=user_id))
            db.commit()
            review = path + "/mailbox/transactions/" + rows[1].id + "/review"
            assert (await owner.post(review, json={"version": 1, "action": "confirm"})).status_code == 422
            payload = {"version": 1, "action": "confirm", "original_consumption_id": original_id}
            assert (await owner.post(review, json={**payload, "amount": "20"})).status_code == 422
            assert (await owner.post(review, json={**payload, "occurred_on": "2026-12-29"})).status_code == 422
            partial = await owner.post(review, json=payload)
            assert partial.status_code == 200, partial.text
            refund_id = partial.json()["consumption_id"]
            original = next(row for row in (await owner.get(path + "/consumptions")).json() if row["id"] == original_id)
            assert original["net_amount"] == "7.3400" and original["refund_status"] == "partial"
            assert original["amount"] == "12.3400" and original["refunded_amount"] == "5.0000"
            page = (await owner.get(path + "/consumptions?paginated=true&kind=expense&limit=1")).json()
            assert page["total"] == 2 and len(page["items"]) == 1
            filtered = (await owner.get(path + "/consumptions/refund-options?currency=CNY&search=Test%20shop")).json()
            assert len(filtered) == 1 and filtered[0]["id"] == original_id
            assert db.get(Distribution, refund_id).item_id == item.id
            overview = (await owner.get(path + "/analysis/overview?year=2026&currency=CNY")).json()
            assert Decimal(overview["annual"]["net"]) == Decimal("7.34")
            assert Decimal(overview["annual"]["project_net"]) == Decimal("7.34")
            reassigned = await owner.put(path + "/distribution", json={"consumption_id": original_id,
                "version": original["version"], "state": "outside", "budget_id": budget.id, "budget_version": 1})
            assert reassigned.status_code == 200, reassigned.text
            assert db.get(Distribution, refund_id).state == "outside"
            # The rest of the refund leaves the original fact visible with a zero net amount.
            rest = service.StatementTransaction(organization_id=org, statement_id=rows[0].statement_id, position=10,
                candidate_json=json.dumps({"kind": "refund", "amount": "7.34", "currency": "CNY",
                    "occurred_on": "2027-01-03", "merchant": "Remaining refund", "issues": []}), fingerprint="remaining")
            db.add(rest)
            db.commit()
            full = await owner.post(path + "/mailbox/transactions/" + rest.id + "/review", json=payload)
            assert full.status_code == 200, full.text
            visible = (await owner.get(path + "/consumptions")).json()
            assert len(visible) == 2
            original = next(row for row in visible if row["id"] == original_id)
            assert original["refund_status"] == "full" and Decimal(original["net_amount"]) == 0
            options = (await owner.get(path + "/consumptions/refund-options?currency=CNY")).json()
            assert original_id not in [item["id"] for item in options]
            overview = (await owner.get(path + "/analysis/overview?year=2026&currency=CNY")).json()
            assert Decimal(overview["annual"]["net"]) == 0
            assert Decimal(overview["annual"]["outside_net"]) == 0
            assert (await owner.delete(path + f"/consumptions/{original_id}?version={original['version']}")).status_code == 422
            distribution = (await owner.get(path + "/distribution?year=2026")).json()
            assert distribution["total"] == 1

    asyncio.run(scenario())


def test_legacy_alert_and_html_attachment():
    from email.message import EmailMessage
    from app.consumption.parsers import parse_message
    html = """<table><tr><td></td><td>卡号末四位</td><td>交易日期</td><td>时间</td><td>币别</td><td>商户名称</td><td>交易金额</td></tr><tr><td></td><td>1234</td><td>20171010</td><td>18:00:00</td><td>人民币</td><td>消费 测试商店</td><td>18.80</td></tr></table>"""
    message = EmailMessage()
    message["Subject"] = "信用管家消费提醒"
    message.set_content("See attachment")
    message.add_attachment(html.encode(), maintype="application", subtype="octet-stream", filename="statement.htm")
    result = parse_message(message.as_bytes(), "cmb")
    assert len(result.transactions) == 1
    assert result.transactions[0]["occurred_on"] == "2017-10-10"
    assert result.transactions[0]["occurred_time"] == "18:00:00"
    assert result.transactions[0]["currency"] == "CNY"
    assert result.transactions[0]["issues"] == []


def test_non_transaction_notice_is_recognized():
    from email.message import EmailMessage
    from app.consumption.parsers import parse_message
    message = EmailMessage()
    message["Subject"] = "欢迎申请招行信用卡，点击查询办卡进度"
    message.set_content("<html></html>", subtype="html")
    assert parse_message(message.as_bytes(), "cmb").reason == "no_transactions"


def test_pdf_statement_text(monkeypatch):
    from app.consumption import parsers
    class Page:
        def extract_text(self):
            return "账单日 2026年07月17日\n交易日 记账日 交易摘要 人民币金额 卡号末四位\n07/01 07/02 测试商店 18.80 1234 18.80(CN)\n07/03 07/04 测试退款 -8.00 1234 -8.00(CN)"
    class Reader:
        is_encrypted = False
        pages = [Page()]
    monkeypatch.setattr(parsers, "PdfReader", lambda source: Reader())
    result = parsers.parse_pdf(b"synthetic")
    assert len(result.transactions) == 2
    assert result.transactions[0]["occurred_on"] == "2026-07-01"
    assert result.transactions[1]["kind"] == "refund"
    assert result.transactions[1]["issues"] == ["original_consumption_required"]


def test_cross_format_statement_identity_requires_all_rows_and_multiplicity():
    from app.consumption.mail_parsing import same_statement
    row = dict(occurred_on="2026-07-01", currency="CNY", card_tail="1234", kind="expense", amount="18.80", merchant="测试商户名称足够长用于PDF截断匹配有限公司")
    short = {**row, "merchant": row["merchant"][:14], "amount": "18.8"}
    assert same_statement([short, short], [row, row])
    assert not same_statement([short], [row, row])
    assert not same_statement([short], [{**row, "amount": "19"}])
    assert not same_statement([short], [{**row, "merchant": "其他商店"}])
    assert not same_statement([short], [{**row, "occurred_on": "2026-07-02"}])


def test_delete_mail_retracts_entries_and_keeps_tombstone(context):
    application, db = context
    async def scenario():
        async with client(application) as owner:
            await register(owner)
            org = await organization(owner)
            message = MailboxMessage(organization_id=org, mailbox_email="123@qq.com", uid_validity="1", uid="99", encrypted_source=cipher().encrypt(statement_mail()).decode())
            db.add(message)
            db.commit()
            service.parse_cached(message.id, lambda: Session(db.bind))
            db.expire_all()
            statement = db.scalar(select(service.MailStatement).where(service.MailStatement.message_id == message.id))
            base = f"/api/v1/organizations/{org}/mailbox"
            pending = db.scalar(select(service.StatementTransaction).where(service.StatementTransaction.statement_id == statement.id, service.StatementTransaction.status == "pending"))
            assert (await owner.delete(base + f"/statements/{statement.id}")).status_code == 204
            db.expire_all()
            assert db.get(MailboxMessage, message.id).status == "deleted"
            assert db.get(service.MailDeletion, message.id)
            assert not list(db.scalars(select(Consumption).where(Consumption.organization_id == org, Consumption.deleted_at.is_(None))))
            assert (await owner.get(base + "/statements")).json() == []
            assert (await owner.get(base + "/review-summary")).json()["pending"] == 0
            assert len((await owner.get(base + "/deleted-messages")).json()) == 1
            assert (await owner.post(base + f"/transactions/{pending.id}/review", json={"version": pending.version, "action": "ignore"})).status_code == 409
            service.parse_cached(message.id, lambda: Session(db.bind))
            assert db.get(MailboxMessage, message.id).status == "deleted"
            assert (await owner.delete(base + f"/statements/{statement.id}")).status_code == 204
    asyncio.run(scenario())


def test_statement_date_order_precedes_pagination(context):
    from types import SimpleNamespace
    from datetime import datetime
    application, db = context
    async def setup():
        async with client(application) as owner:
            await register(owner)
            return await organization(owner)
    org = asyncio.run(setup())
    for index, day in enumerate(["2025-10-17", "2026-09-17", "2026-01-17", None]):
        message = MailboxMessage(organization_id=org, mailbox_email="123@qq.com", uid_validity="1", uid=str(index), encrypted_source="", status="parsed")
        db.add(message)
        db.flush()
        statement = service.MailStatement(organization_id=org, message_id=message.id, parser="test", parser_version="1", reason="review_completed", content_hash=str(index), parsed_at=datetime(2026, 10, 16, index))
        db.add(statement)
        db.flush()
        if day:
            db.add(service.StatementTransaction(organization_id=org, statement_id=statement.id, position=0, candidate_json=json.dumps({"occurred_on":day}), fingerprint=str(index), status="ignored"))
    db.commit()
    actor = SimpleNamespace(organization_id=org)
    assert service.list_statements(0, 1, actor, db)[0]["end_date"] == "2026-09-17"
    assert service.list_statements(1, 1, actor, db)[0]["end_date"] == "2026-01-17"
    assert service.list_statements(3, 1, actor, db)[0]["end_date"] is None


def test_refund_options_exclude_later_expenses(context):
    application, db = context
    async def scenario():
        async with client(application) as owner:
            user_id = await register(owner)
            org = await organization(owner)
            for day in [date(2026, 1, 1), date(2026, 1, 10), date(2026, 1, 11)]:
                db.add(Consumption(organization_id=org, created_by=user_id, occurred_on=day, accounting_on=day, amount=Decimal("10"), currency="CNY", kind="expense", merchant="Filter shop", source="manual", status="confirmed"))
            db.commit()
            path = f"/api/v1/organizations/{org}/consumptions/refund-options"
            response = await owner.get(path + "?currency=CNY&search=Filter&occurred_on=2026-01-10")
            assert response.status_code == 200
            assert [r["occurred_on"] for r in response.json()] == ["2026-01-10", "2026-01-01"]
            assert len((await owner.get(path + "?occurred_on=2026-01-01")).json()) == 1
            assert (await owner.get(path + "?occurred_on=invalid")).status_code == 422
    asyncio.run(scenario())
