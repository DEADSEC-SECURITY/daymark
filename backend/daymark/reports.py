from datetime import date, timedelta
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import extract, select

from .db import Account, Category, SavedReport, Transaction
from .recurring import CURRENCY_PATTERN
from .reporting_ledger import cash_flow_query, effective_ledger, totals
from .security import require_profile


class ReportInput(BaseModel):
    start: date
    end: date
    currency: str = Field(pattern=CURRENCY_PATTERN)
    account_id: str | None = Field(default=None, max_length=36)
    category_id: str | None = Field(default=None, max_length=36)
    merchant: str = Field(default="", max_length=250)
    group: Literal["category", "account", "merchant"] = "category"


class SavedInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    filters: ReportInput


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


def report_filters(profile_id, body, ledger):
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


def view_json(row):
    return {"id": row.id, "name": row.name, "filters": row.configuration}


def mount_reports_routes(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}"

    @app.post(prefix + "/reports/query")
    def report(profile_id: str, body: ReportInput, db: Database, user: ReadUser):
        require_profile(db, user, profile_id)
        validate_report(profile_id, body, db)
        ledger = effective_ledger(profile_id, body.start, body.end, body.currency)
        conditions = tuple(report_filters(profile_id, body, ledger))
        dimension = {"account": ledger.c.account_id, "category": ledger.c.category_id, "merchant": ledger.c.merchant}[body.group]
        rows = [{"key": key, **totals(income, spending)}
                for key, income, spending in db.execute(cash_flow_query(ledger, dimension).where(*conditions))]
        current = totals(sum(row["income"] for row in rows), sum(row["spending"] for row in rows))
        year, month = extract("year", ledger.c.date), extract("month", ledger.c.date)
        trend = [{"month": f"{int(y):04d}-{int(m):02d}", **totals(income, spending)}
                 for y, m, income, spending in db.execute(
                     cash_flow_query(ledger, year, month).where(*conditions).order_by(year, month))]
        width = (body.end - body.start).days + 1
        previous_start, previous_end = body.start - timedelta(days=width), body.start - timedelta(days=1)
        previous = effective_ledger(profile_id, previous_start, previous_end, body.currency)
        income, spending = db.execute(
            cash_flow_query(previous).where(*report_filters(profile_id, body, previous))).one()
        currencies = list(db.scalars(select(Transaction.currency).where(
            Transaction.profile_id == profile_id).distinct().order_by(Transaction.currency)))
        return {"current": current, "previous": {"start": previous_start, "end": previous_end,
                                                 **totals(income, spending)},
                "rows": sorted(rows, key=lambda row: (-abs(row["spending"]), -abs(row["income"]), row["key"] or "")),
                "trend": trend, "currencies": currencies}

    @app.get(prefix + "/saved-reports")
    def list_views(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id)
        return [view_json(row) for row in db.scalars(select(SavedReport).where(
            SavedReport.profile_id == profile_id).order_by(SavedReport.name, SavedReport.id))]

    def save_view(profile_id, body, db, report_id=None):
        validate_report(profile_id, body.filters, db)
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "Enter a report name")
        row = db.get(SavedReport, report_id) if report_id else SavedReport(profile_id=profile_id)
        if not row or row.profile_id != profile_id:
            raise HTTPException(404, "Report not found")
        row.name, row.configuration = name, body.filters.model_dump(mode="json")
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
