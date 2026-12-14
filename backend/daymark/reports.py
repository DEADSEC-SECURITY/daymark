from datetime import date, timedelta
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import extract, func, select

from .db import Account, Category, SavedReport, Transaction, now
from .fx import REFERENCE_CURRENCIES, CurrencyConversion
from .recurring import CURRENCY_PATTERN
from .reporting_ledger import (cash_flow_query, cash_flow_rows, effective_ledger, first_report_tag,
                               income_part, report_tag_filter, totals)
from .security import require_profile


class ReportInput(BaseModel):
    start: date
    end: date
    currency: str = Field(pattern=CURRENCY_PATTERN)
    account_id: str | None = Field(default=None, max_length=36)
    category_id: str | None = Field(default=None, max_length=36)
    merchant: str = Field(default="", max_length=250)
    tag: str = Field(default="", max_length=32)
    convert_currency: bool = False
    group: Literal["category", "category_group", "account", "merchant", "tag"] = "category"


class ReportPresentation(BaseModel):
    mode: Literal["cash-flow", "spending", "income"]
    chart: Literal["sankey", "trend", "donut", "breakdown", "treemap"]
    bars: Literal["grouped", "stacked"] = "grouped"


class SavedInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    filters: ReportInput
    presentation: ReportPresentation | None = None


def validate_report(profile_id, body, db):
    width = (body.end - body.start).days
    if not 0 <= width <= 730 or not 1900 <= body.start.year <= body.end.year <= 2200:
        raise HTTPException(422, "Choose a date range of up to two years")
    if body.account_id:
        account = db.get(Account, body.account_id)
        if not account or account.profile_id != profile_id:
            raise HTTPException(422, "Choose an account from this profile")
    if body.category_id and body.category_id != "uncategorized":
        category = db.get(Category, body.category_id)
        if not category or category.profile_id != profile_id:
            raise HTTPException(422, "Choose a category from this profile")


def report_filters(db, profile_id, body, ledger):
    if body.account_id:
        yield ledger.c.account_id == body.account_id
    if body.category_id == "uncategorized":
        yield ledger.c.category_id.is_(None)
    elif body.category_id:
        fields = select(Category.id).where(Category.profile_id == profile_id,
                                           (Category.id == body.category_id) | (Category.parent_id == body.category_id))
        yield ledger.c.category_id.in_(fields)
    if body.merchant.strip():
        yield ledger.c.merchant.icontains(body.merchant.strip(), autoescape=True)
    if body.tag.strip():
        yield report_tag_filter(db, ledger.c.tags, body.tag)


def report_dimension(ledger, group):
    return {"account": ledger.c.account_id, "category": ledger.c.category_id, "merchant": ledger.c.merchant,
            "category_group": func.coalesce(Category.parent_id, ledger.c.category_id),
            "tag": first_report_tag(ledger.c.tags)}[group]


def converted_portion(conversion, currency, day, offset, amount):
    # Difference of rounded endpoints keeps the last cent on the final part
    # even when earlier splits or partial refunds are outside this report.
    end = conversion.minor(offset + abs(amount), currency, day)
    if end is None:
        return None
    start = conversion.minor(offset, currency, day)["amount"] if offset else 0
    return (end["amount"] - start) * (-1 if amount < 0 else 1)


def add_refund(group, row, basis, fx):
    # A single credit can cover multiple splits in the same report group.
    group["hasRefund"] = True
    refunds = group.setdefault("refunds", [])
    if not refunds or refunds[-1]["id"] != row.transaction_id:
        refunds.append({"id": row.transaction_id, "date": row.date, "purchaseDate": row.purchase_date,
                        "basis": 0, "fx": 0})
    refunds[-1]["basis"] += basis
    refunds[-1]["fx"] += fx


def converted_report(db, profile_id, body, previous_start, previous_end):
    conversion = CurrencyConversion(body.currency, now().date())
    ledger = effective_ledger(profile_id, previous_start, body.end)
    c = ledger.c
    query = cash_flow_rows(ledger, c.date, c.currency, report_dimension(ledger, body.group).label("dimension"),
                           c.transaction_id, c.merchant, c.amount, c.purchase_date, c.basis_offset, c.prior,
                           income_part(ledger).label("is_income"))
    groups, months, differences = {}, {}, {}
    missing_dates, missing_fx = set(), set()
    current = totals(0, 0)
    previous = {"start": previous_start, "end": previous_end, **totals(0, 0)}
    for row in db.execute(query.where(*report_filters(db, profile_id, body, ledger))
                          .order_by(c.date, c.transaction_id).execution_options(yield_per=1000)):
        day, source, key = row.date, row.currency, row.dimension
        basis_date = row.purchase_date or day
        offset, amount = int(row.basis_offset), int(row.amount)
        basis = converted_portion(conversion, source, basis_date, offset, amount)
        if basis is None:
            missing_dates.add(basis_date)
            continue
        fx = 0
        if row.purchase_date and source != body.currency and basis_date != day:
            credit = converted_portion(conversion, source, day, offset - int(row.prior), amount)
            # Preserve the known spending reversal when only the refund rate is unavailable.
            if credit is None:
                missing_fx.add(row.transaction_id)
            # Identical rates must never manufacture FX from partial-credit rounding.
            elif not row.prior or conversion.value(1, source, day)[0] != conversion.value(1, source, basis_date)[0]:
                fx = credit - basis
                if day >= body.start:
                    entry = differences.setdefault(row.transaction_id, {
                        "id": row.transaction_id, "merchant": row.merchant, "date": day,
                        "purchaseDate": basis_date, "basis": 0, "credit": 0, "fx": 0,
                    })
                    entry["basis"] += basis
                    entry["credit"] += credit
                    entry["fx"] += fx
        converted = totals(basis, 0) if row.is_income else totals(0, -basis)
        if fx:
            converted["fx"] = fx
            converted["net"] += fx
        buckets = [previous]
        if day >= body.start:
            period = day.isoformat()[:7]
            month = months.setdefault(period, {"month": period, **totals(0, 0), "groups": {}})
            group = groups.setdefault(key, {"key": key, **totals(0, 0)})
            month_group = month["groups"].setdefault(key, {"key": key, **totals(0, 0)})
            if row.purchase_date:
                add_refund(group, row, basis, fx)
            buckets = [current, group, month, month_group]
        for bucket in buckets:
            for metric, value in converted.items():
                bucket[metric] = bucket.get(metric, 0) + value
    return {
        "current": current,
        "previous": previous,
        "refundFx": [entry for entry in reversed(differences.values()) if entry["fx"]],
        "rows": sorted(groups.values(), key=lambda row: (-abs(row["spending"]), -abs(row["income"]), row["key"] or "")),
        "trend": [{**month, "groups": list(month["groups"].values())} for month in months.values()],
        "displayCurrency": body.currency,
        "missingRateDays": len(missing_dates),
        "missingRefundRates": len(missing_fx),
    }


def view_json(row):
    filters = dict(row.configuration)
    presentation = filters.pop("presentation", None)
    result = {"id": row.id, "name": row.name, "filters": filters}
    if presentation:
        result["presentation"] = presentation
    return result


def mount_reports_routes(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}"

    @app.post(prefix + "/reports/query")
    def report(profile_id: str, body: ReportInput, db: Database, user: ReadUser):
        profile = require_profile(db, user, profile_id)
        if (body.tag or body.group == "tag") and profile.owner_id != user.id:
            raise HTTPException(403, "Report tags are private to the profile owner")
        validate_report(profile_id, body, db)
        width = (body.end - body.start).days + 1
        previous_start, previous_end = body.start - timedelta(days=width), body.start - timedelta(days=1)
        currencies = list(db.scalars(select(Transaction.currency).where(
            Transaction.profile_id == profile_id).distinct().order_by(Transaction.currency)))
        if body.convert_currency:
            if body.currency not in REFERENCE_CURRENCIES:
                raise HTTPException(422, "Choose a supported display currency.")
            return {**converted_report(db, profile_id, body, previous_start, previous_end), "currencies": currencies}
        ledger = effective_ledger(profile_id, body.start, body.end, body.currency)
        conditions = tuple(report_filters(db, profile_id, body, ledger))
        dimension = report_dimension(ledger, body.group)
        rows = [{"key": key, **totals(income, spending)}
                for key, income, spending in db.execute(cash_flow_query(ledger, dimension).where(*conditions))]
        by_key = {row["key"]: row for row in rows}
        c = ledger.c
        credits = cash_flow_rows(ledger, dimension.label("dimension"), c.transaction_id, c.date,
                                 c.purchase_date, c.amount).where(c.refund, *conditions)
        for credit in db.execute(credits.order_by(c.date, c.transaction_id)):
            if credit.dimension in by_key:
                add_refund(by_key[credit.dimension], credit, int(credit.amount), 0)
        current = totals(sum(row["income"] for row in rows), sum(row["spending"] for row in rows))
        year, month = extract("year", ledger.c.date), extract("month", ledger.c.date)
        trend = {}
        for y, m, key, income, spending in db.execute(
                cash_flow_query(ledger, year, month, dimension).where(*conditions).order_by(year, month)):
            period = f"{int(y):04d}-{int(m):02d}"
            point = trend.setdefault(period, {"month": period, **totals(0, 0), "groups": []})
            group = totals(income, spending)
            for metric, amount in group.items():
                point[metric] += amount
            point["groups"].append({"key": key, **group})
        previous = effective_ledger(profile_id, previous_start, previous_end, body.currency)
        income, spending = db.execute(
            cash_flow_query(previous).where(*report_filters(db, profile_id, body, previous))).one()
        return {"current": current, "previous": {"start": previous_start, "end": previous_end,
                                                 **totals(income, spending)},
                "rows": sorted(rows, key=lambda row: (-abs(row["spending"]), -abs(row["income"]), row["key"] or "")),
                "trend": list(trend.values()), "currencies": currencies}

    @app.get(prefix + "/saved-reports")
    def list_views(profile_id: str, db: Database, user: ReadUser):
        profile = require_profile(db, user, profile_id)
        return [view_json(row) for row in db.scalars(select(SavedReport).where(
            SavedReport.profile_id == profile_id).order_by(SavedReport.name, SavedReport.id))
            if profile.owner_id == user.id or not (row.configuration.get("tag") or row.configuration.get("group") == "tag")]

    def save_view(profile_id, body, db, report_id=None):
        validate_report(profile_id, body.filters, db)
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "Enter a report name")
        row = db.get(SavedReport, report_id) if report_id else SavedReport(profile_id=profile_id)
        if not row or row.profile_id != profile_id:
            raise HTTPException(404, "Report not found")
        configuration = body.filters.model_dump(mode="json", exclude={"convert_currency"})
        if body.presentation:
            configuration["presentation"] = body.presentation.model_dump()
        row.name, row.configuration = name, configuration
        db.add(row)
        db.commit()
        return view_json(row)

    @app.post(prefix + "/saved-reports", status_code=201)
    def create_view(profile_id: str, body: SavedInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        return save_view(profile_id, body, db)

    @app.put(prefix + "/saved-reports/{report_id}")
    def update_view(profile_id: str, report_id: str, body: SavedInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        return save_view(profile_id, body, db, report_id)

    @app.delete(prefix + "/saved-reports/{report_id}", status_code=204)
    def delete_view(profile_id: str, report_id: str, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        row = db.get(SavedReport, report_id)
        if row and row.profile_id == profile_id:
            db.delete(row)
            db.commit()
