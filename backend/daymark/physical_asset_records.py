"""Classification and daily snapshots for manually held physical assets."""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select

from .db import PhysicalAssetValuation, now

PHYSICAL_TYPES = {"coin", "trading_card", "watch", "real_estate", "physical"}


def is_physical_holding(row):
    return row.get("assetType") in PHYSICAL_TYPES or row.get("pricing") == "metal"


def reference_value(row):
    return {**row, **row.get("referenceValuation", {})}


def valuation_point(row):
    reference = reference_value(row)
    return {
        "currency": row["currency"], "quantity": row["quantity"], "unitValue": row["quote"],
        "value": row["marketValue"], "source": "appraisal" if row.get("appraisal", {}).get("active")
        else "metal" if row["pricing"] == "metal" else "recorded",
        "referenceUnitValue": reference["quote"], "referenceAsOf": reference["valuationDate"],
    }


def record_physical_valuations(db, account, previous, holdings):
    old_positions = {row["id"]: row for row in previous if is_physical_holding(row)}
    today = now().date()
    for row in holdings:
        if not is_physical_holding(row):
            continue
        old = old_positions.get(row["id"])
        if old == row:
            continue
        key = (account.profile_id, account.id, row["id"])
        if old and not old.get("appraisal", {}).get("active"):
            first = date.fromisoformat(old["valuationDate"])
            if first < today and db.scalar(select(PhysicalAssetValuation.date).where(
                PhysicalAssetValuation.profile_id == key[0], PhysicalAssetValuation.account_id == key[1],
                PhysicalAssetValuation.holding_id == key[2],
            ).limit(1)) is None:
                db.add(PhysicalAssetValuation(profile_id=key[0], account_id=key[1], holding_id=key[2],
                                              date=first, data=valuation_point(old)))
        point = db.get(PhysicalAssetValuation, (*key, today))
        if point is None:
            point = PhysicalAssetValuation(profile_id=key[0], account_id=key[1], holding_id=key[2], date=today)
            db.add(point)
        point.data = valuation_point(row)


def money_text(amount):
    return format(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")
