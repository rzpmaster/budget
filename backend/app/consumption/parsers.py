"""Versioned bank parsers. No network access or automatic confirmation."""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from email import policy
from email.parser import BytesParser

from bs4 import BeautifulSoup


@dataclass
class ParseResult:
    parser: str = "unknown"
    version: str = "1"
    reason: str = "unsupported_bank"
    transactions: list[dict] = field(default_factory=list)
    period_end: date | None = None


def bank_date(value: str, period_end: date | None) -> str | None:
    value = re.sub(r"\s", "", value)
    try:
        if re.fullmatch(r"20\d{2}[-/]\d{1,2}[-/]\d{1,2}", value):
            return date(*map(int, re.split(r"[-/]", value))).isoformat()
        parts = re.fullmatch(r"(\d{2})/?(\d{2})", value)
        if parts and period_end:
            month, day = map(int, parts.groups())
            year = period_end.year - (month > period_end.month)
            candidate = date(year, month, day)
            if 0 <= (period_end - candidate).days <= 62:
                return candidate.isoformat()
    except ValueError:
        pass
    return None


def bank_amount(value: str) -> tuple[str | None, str | None]:
    value = value.replace("\xa0", "").replace(" ", "").replace(",", "").replace("，", "")
    value = re.sub(r"^(?:RMB|CNY|USD|HKD|JPY|EUR|人民币|美元|港币|日元|欧元|[¥￥$])", "", value, flags=re.IGNORECASE)
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1]
    if not re.fullmatch(r"[+-]?\d+(?:\.\d{1,4})?", value):
        return None, None
    try:
        amount = Decimal(value)
        if not amount or abs(amount) >= Decimal(1000000000000000):
            return None, None
        return str(abs(amount)), "refund" if amount < 0 else "expense"
    except InvalidOperation:
        return None, None


class CmbParser:
    name = "cmb_html_statement"
    version = "1.0.0"

    def matches(self, subject: str, html: str) -> bool:
        return "招商银行" in subject or "招商银行" in BeautifulSoup(html, "html.parser").get_text()

    def parse(self, html: str) -> ParseResult:
        result = ParseResult(parser=self.name, version=self.version, reason="transaction_table_missing")
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(" ", strip=True)
        # Use an explicit statement period/month, never the current year or mail arrival date.
        ranges = re.findall(r"(20\d{2}/\d{1,2}/\d{1,2})\s*(?:到|至|—|~)\s*(20\d{2}/\d{1,2}/\d{1,2})", text)
        month = re.search(r"(20\d{2})年\s*(\d{1,2})月\s*信用卡账单", text)
        try:
            if ranges:
                result.period_end = date(*map(int, ranges[0][1].split("/")))
            elif month:
                import calendar
                year, number = map(int, month.groups())
                result.period_end = date(year, number, calendar.monthrange(year, number)[1])
        except ValueError:
            pass
        headers = None
        for tr in soup.find_all("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"], recursive=False)]
            normalized = [re.sub(r"\s", "", value) for value in cells]
            if "交易日" in normalized or "交易日期" in normalized:
                if "交易摘要" in normalized and any("金额" in value for value in normalized):
                    headers = normalized
                continue
            if not headers:
                continue
            if len(cells) != len(headers):
                if cells and any(re.fullmatch(r"\d{4}|\d{2}/\d{2}", value) for value in cells):
                    result.transactions.append({"issues": ["malformed_row"], "kind": "unknown"})
                continue
            row = dict(zip(headers, cells))
            raw_day = row.get("交易日", row.get("交易日期", ""))
            if not re.fullmatch(r"\d{4}|\d{2}/\d{2}|20\d{2}[-/]\d{2}[-/]\d{2}", raw_day) and not re.fullmatch(r"\d{4}", row.get("卡号末四位", "")):
                continue
            amount_header = next((key for key in headers if key in ("人民币金额", "美元金额", "交易金额")), None)
            if not amount_header:
                continue
            raw_amount = row[amount_header]
            amount, kind = bank_amount(raw_amount)
            currency = "CNY" if amount_header == "人民币金额" else "USD" if amount_header == "美元金额" else None
            if currency is None:
                for code in ("CNY", "USD", "HKD", "JPY", "EUR"):
                    if code in raw_amount.upper():
                        currency = code
                        break
            description = row.get("交易摘要", "")[:160]
            if re.search(r"还款|缴款|自动扣款|转账还|REPAYMENT|PAYMENT\s+RECEIVED", description, re.IGNORECASE):
                kind = "repayment"
            elif re.search(r"退款|退货|撤销|REFUND|REVERSAL", description, re.IGNORECASE):
                kind = "refund"
            tail = re.sub(r"\s", "", row.get("卡号末四位", row.get("卡号后四位", "")))
            tail = tail if re.fullmatch(r"\d{4}", tail) else None
            occurred = bank_date(raw_day, result.period_end)
            posted = bank_date(row.get("记账日", row.get("入账日", "")), result.period_end)
            issues = []
            for valid, issue in [(amount, "invalid_amount"), (currency, "unknown_currency"),
                                 (occurred, "ambiguous_date")]:
                if not valid:
                    issues.append(issue)
            if kind == "refund":
                issues.append("original_consumption_required")
            result.transactions.append({"occurred_on": occurred, "posted_on": posted,
                "amount": amount, "currency": currency, "kind": kind or "unknown",
                "merchant": description, "card_tail": tail, "issues": issues})
        if result.transactions:
            result.reason = "review_required"
        return result


BANK_PARSERS = {"cmb": CmbParser()}
PARSERS = tuple(BANK_PARSERS.values())


def parse_message(raw: bytes, bank: str | None = None) -> ParseResult:
    message = BytesParser(policy=policy.default).parsebytes(raw)
    html_parts = []
    attachments = False
    for part in message.walk():
        if part.get_content_disposition() == "attachment" or part.get_content_type() not in ("text/html", "text/plain", "multipart/mixed", "multipart/alternative", "multipart/related"):
            if not part.is_multipart():
                attachments = True
            continue
        if part.get_content_type() == "text/html":
            content = part.get_content()
            if isinstance(content, str):
                html_parts.append(content)
    html = "\n".join(html_parts)
    for parser in ([BANK_PARSERS[bank]] if bank in BANK_PARSERS else [] if bank is not None else PARSERS):
        if bank is not None or parser.matches(str(message.get("Subject", "")), html):
            result = parser.parse(html)
            if not result.transactions and attachments:
                result.reason = "unsupported_attachment"
            return result
    return ParseResult(reason="unsupported_attachment" if attachments else "unsupported_bank")
