"""Explainable refund suggestions. Ranking never writes or confirms a refund."""
import re
import unicodedata
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher

from sqlalchemy import select

from app.consumption.models import Consumption
from app.consumption.refunds import annotate
from app.consumption.schemas import ConsumptionRead


def merchant_key(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).lower().strip()
    value = re.sub(r"^(?:(?:支付宝|财付通|微信支付|美团支付|京东支付|银联支付)\s*[-:：－—]?\s*)+", "", value)
    value = re.sub(r"退款|退货|撤销|refund|reversal", "", value, flags=re.IGNORECASE)
    return re.sub(r"[\W_]+", "", value)


def suggestions(db, organization_id: str, amount: Decimal, currency: str, occurred_on: date, merchant: str):
    rows = annotate(db, db.scalars(select(Consumption).where(
        Consumption.organization_id == organization_id, Consumption.kind == "expense",
        Consumption.status == "confirmed", Consumption.deleted_at.is_(None),
        Consumption.currency == currency, Consumption.occurred_on <= occurred_on,
    )).all())
    key = merchant_key(merchant)
    matches = []
    for item in rows:
        if item.net_amount < amount:
            continue
        other = merchant_key(item.merchant or item.description)
        # A payment platform alone does not identify the underlying merchant.
        if len(key) < 2 or len(other) < 2:
            continue
        similarity = SequenceMatcher(None, key, other, autojunk=False).ratio()
        if similarity < 0.65:
            continue
        days = (occurred_on - item.occurred_on).days
        exact = item.net_amount == amount
        amount_fit = Decimal(1) if exact else amount / item.net_amount
        recency = max(Decimal(0), Decimal(1) - Decimal(days) / Decimal(365))
        score = Decimal(str(similarity)) * Decimal("0.55") + amount_fit * Decimal("0.30") + recency * Decimal("0.15")
        reasons = ["merchant_exact" if key == other else "merchant_similar",
                   "amount_exact" if exact else "partial_refund", "time_distance"]
        matches.append({"consumption": ConsumptionRead.model_validate(item), "score": round(float(score), 6),
                        "days": days, "reasons": reasons, "merchant_exact": key == other,
                        "amount_exact": exact})
    matches.sort(key=lambda item: (-item["score"], item["days"], item["consumption"].id))
    recommended = None
    if matches:
        best = matches[0]
        gap = best["score"] - matches[1]["score"] if len(matches) > 1 else 1
        if best["merchant_exact"] and best["amount_exact"] and best["days"] <= 180 and gap >= 0.08:
            recommended = best["consumption"].id
    return {"recommended_id": recommended, "ambiguous": len(matches) > 1 and not recommended,
            "matches": [{key: value for key, value in item.items() if key not in ("merchant_exact", "amount_exact")}
                        for item in matches[:5]]}
