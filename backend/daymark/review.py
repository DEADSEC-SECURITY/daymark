from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select

from .activity_flags import unusual_activity
from .ai_categorization import review_suggestions
from .db import AICategoryAssessment, Transaction, TransactionSplit, now
from .ledger import find_category, needs_review, remember, transaction_json
from .security import lock_owned_profile, require_profile


class ReviewInput(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)
    category_id: str | None = None
    merchant: str | None = Field(default=None, max_length=120)
    tags: list[str] | None = Field(default=None, max_length=12)
    review_status: Literal["needs_review", "reviewed"] | None = None


class SplitPart(BaseModel):
    category_id: str
    amount: int = Field(ge=-100_000_000_00, le=100_000_000_00)


class SplitInput(BaseModel):
    parts: list[SplitPart] = Field(max_length=20)


class SuggestionInput(BaseModel):
    category_id: str = Field(max_length=36)
    action: Literal["accept", "dismiss"]
    remember: bool = False


def needs_review_condition():
    return or_(Transaction.review_status == "needs_review", and_(
        Transaction.review_status.is_(None), Transaction.pending.is_(False),
        or_(Transaction.refund_category_id == "", and_(Transaction.refund_category_id.is_(None),
                                                      Transaction.category_id.is_(None), ~Transaction.splits.any())),
    ))


def owned_rows(db, profile_id, ids):
    rows = list(db.scalars(select(Transaction).where(
        Transaction.profile_id == profile_id, Transaction.id.in_(ids),
    )))
    if len(rows) != len(set(ids)):
        raise HTTPException(404, "A transaction no longer exists")
    return rows


def normalized_tags(tags):
    normalized = {}
    for value in tags or []:
        clean = value.strip()
        if not clean or len(clean) > 32:
            raise HTTPException(422, "Tags must contain 1 to 32 characters")
        normalized.setdefault(clean.casefold(), clean)
    return list(normalized.values())


def imported_tags(raw):
    labels = (label.strip() for label in raw.split(","))
    return normalized_tags(label for label in labels if 1 <= len(label) <= 32)[:12]


def mount_review_routes(app, Database, ReadUser, WriteUser, settings):
    prefix = "/api/profiles/{profile_id}"

    @app.get(prefix + "/review")
    def review_inbox(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        condition = (Transaction.profile_id == profile_id, needs_review_condition())
        count = db.scalar(select(func.count()).select_from(Transaction).where(*condition))
        rows = list(db.scalars(select(Transaction).where(*condition)
                              .order_by(Transaction.date.desc(), Transaction.id).limit(100)))
        suggestions = review_suggestions(db, settings, profile_id, rows)
        return {"count": count, "rows": [transaction_json(row, include_import_details=True) for row in rows],
                "suggestions": suggestions,
                "unusual": unusual_activity(db, profile_id, now().date())}

    @app.put(prefix + "/review/{transaction_id}/suggestion", status_code=204)
    def review_ai_suggestion(profile_id: str, transaction_id: str, body: SuggestionInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        row = owned_rows(db, profile_id, [transaction_id])[0]
        proposal = review_suggestions(db, settings, profile_id, [row]).get(transaction_id)
        if not proposal or proposal["categoryId"] != body.category_id:
            raise HTTPException(409, "This suggestion has changed. Reload Review and try again.")
        if body.action == "accept":
            row.category_id, row.category_source, row.category_reason = body.category_id, "manual", None
            row.review_status = "reviewed"
            if body.remember:
                remember(db, row, body.category_id)
        db.get(AICategoryAssessment, transaction_id).category_id = None
        db.commit()

    @app.patch(prefix + "/review")
    def edit_review(profile_id: str, body: ReviewInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        changes = body.model_fields_set - {"ids"}
        if not changes:
            raise HTTPException(422, "Choose a transaction change")
        rows = owned_rows(db, profile_id, body.ids)
        if "category_id" in changes:
            if any(row.refund_category_id is not None for row in rows):
                raise HTTPException(422, "Change the category on the original purchase for linked refunds.")
            if body.category_id:
                find_category(db, profile_id, body.category_id, assignable=True)
        tags = normalized_tags(body.tags) if "tags" in changes else None
        for row in rows:
            if "review_status" not in changes and needs_review(row):
                row.review_status = "needs_review"
            if "category_id" in changes:
                row.category_id, row.category_source, row.category_reason = body.category_id, "manual", None
            if "merchant" in changes:
                row.merchant_override = (body.merchant or "").strip() or None
            if "tags" in changes:
                row.tags = tags
            if "review_status" in changes:
                row.review_status = body.review_status
        db.commit()
        return {"rows": [transaction_json(row, include_import_details=True) for row in rows]}

    @app.put(prefix + "/transactions/{transaction_id}/splits")
    def save_splits(profile_id: str, transaction_id: str, body: SplitInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        row = owned_rows(db, profile_id, [transaction_id])[0]
        if row.refund_category_id is not None:
            raise HTTPException(422, "A linked refund uses the category from its original purchase.")
        if body.parts:
            if len(body.parts) < 2 or sum(part.amount for part in body.parts) != row.amount:
                raise HTTPException(422, "Split amounts must add up to the transaction total")
            for part in body.parts:
                if part.amount == 0 or (part.amount > 0) != (row.amount > 0):
                    raise HTTPException(422, "Use nonzero split amounts in the same direction as the transaction")
                find_category(db, profile_id, part.category_id, assignable=True)
        if needs_review(row):
            row.review_status = "needs_review"
        row.splits.clear()
        db.flush()
        row.splits = [TransactionSplit(position=index, category_id=part.category_id, amount=part.amount)
                      for index, part in enumerate(body.parts)]
        db.commit()
        return transaction_json(row, include_import_details=True)
