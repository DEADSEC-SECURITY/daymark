from hashlib import sha256
import json
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from .db import Account, Category, Rule, TaxRule, Transaction, TransactionSplit, now
from .ledger import category_json, classify, find_category, normalize, profile_rules, provider_categories, rule_json, rule_matches, transaction_json
from .security import require_profile


class CategoryInput(BaseModel):
    name: str = Field(min_length=1, max_length=48)
    parent_id: str | None = None
    kind: Literal["income", "expense", "transfer"] = "expense"
    group: bool = False
    icon: str | None = Field(default=None, max_length=40, pattern=r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")


class CategoryMove(BaseModel):
    parent_id: str | None = None
    before_id: str | None = None


class RuleInput(BaseModel):
    phrase: str = Field(default="", max_length=80)
    match: Literal["merchant", "phrase", "any"]
    category_id: str
    priority: int = Field(default=10, ge=0, le=100)
    enabled: bool = True
    account_id: str | None = Field(default=None, max_length=36)
    minimum: int | None = Field(default=None, ge=0, le=100_000_000_00)
    maximum: int | None = Field(default=None, ge=0, le=100_000_000_00)
    flag_review: bool = False


class RuleApply(BaseModel):
    preview: str = Field(pattern=r"^[0-9a-f]{64}$")


def siblings(db, profile_id, parent_id, kind, excluded=None):
    return list(db.scalars(select(Category).where(
        Category.profile_id == profile_id, Category.parent_id == parent_id,
        Category.kind == kind, Category.archived_at.is_(None), Category.id != (excluded or ""),
    ).order_by(Category.position, Category.id)))


def check_name(name, rows):
    value = normalize(name)
    if not value or value == "uncategorized":
        raise HTTPException(422, "Choose another category name")
    if any(normalize(row.name) == value for row in rows):
        raise HTTPException(409, "A category with that name already exists in this group")


def mount_settings_routes(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}"

    @app.post(prefix + "/categories", status_code=201)
    def create_category(profile_id: str, body: CategoryInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        parent = find_category(db, profile_id, body.parent_id) if body.parent_id else None
        if parent and (not parent.group or body.group):
            raise HTTPException(422, "Choose a category group")
        kind = parent.kind if parent else body.kind
        rows = siblings(db, profile_id, body.parent_id, kind)
        name = body.name.strip()
        check_name(name, rows)
        row = Category(profile_id=profile_id, name=name, parent_id=body.parent_id,
                       kind=kind, group=body.group, icon=body.icon, position=(rows[-1].position + 1 if rows else 0))
        db.add(row)
        db.commit()
        return category_json(row)

    @app.patch(prefix + "/categories/{category_id}")
    def rename_category(profile_id: str, category_id: str, body: CategoryInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        row = find_category(db, profile_id, category_id)
        name = body.name.strip()
        check_name(name, siblings(db, profile_id, row.parent_id, row.kind, row.id))
        row.name = name
        if "icon" in body.model_fields_set:
            row.icon = body.icon
        db.commit()
        return category_json(row)

    @app.post(prefix + "/categories/{category_id}/move")
    def move_category(profile_id: str, category_id: str, body: CategoryMove, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        row = find_category(db, profile_id, category_id)
        parent = find_category(db, profile_id, body.parent_id) if body.parent_id else None
        if parent and (not parent.group or row.group):
            raise HTTPException(422, "Choose a category group")
        kind = parent.kind if parent else row.kind
        rows = siblings(db, profile_id, body.parent_id, kind, row.id)
        check_name(row.name, rows)
        ids = [peer.id for peer in rows]
        if body.before_id and body.before_id not in ids:
            raise HTTPException(422, "Choose a valid position")
        row.parent_id, row.kind = body.parent_id, kind
        rows.insert(ids.index(body.before_id) if body.before_id else len(rows), row)
        for index, peer in enumerate(rows):
            peer.position = index
        db.commit()
        return category_json(row)

    @app.delete(prefix + "/categories/{category_id}", status_code=204)
    def delete_category(profile_id: str, category_id: str, db: Database, user: WriteUser, replacement: str | None = None):
        require_profile(db, user, profile_id, owner=True, lock=True)
        row = find_category(db, profile_id, category_id)
        if db.scalar(select(Category.id).where(Category.profile_id == profile_id,
                                               Category.parent_id == row.id, Category.archived_at.is_(None)).limit(1)):
            raise HTTPException(409, "Move the categories in this group first")
        if replacement == category_id:
            raise HTTPException(422, "Choose another replacement category")
        if replacement:
            find_category(db, profile_id, replacement, assignable=True)
        splits = list(db.scalars(select(TransactionSplit).where(
            TransactionSplit.profile_id == profile_id, TransactionSplit.category_id == row.id)))
        if splits and not replacement:
            raise HTTPException(409, "Choose a replacement category for existing splits")
        for split in splits:
            split.category_id = replacement
        for entry in db.scalars(select(Transaction).where(Transaction.profile_id == profile_id, Transaction.category_id == row.id)):
            entry.category_id, entry.category_source, entry.category_reason = replacement, "manual", None
        for rule in db.scalars(select(Rule).where(Rule.profile_id == profile_id, Rule.category_id == row.id)):
            if replacement:
                rule.category_id = replacement
            else:
                db.delete(rule)
        # A tax choice made for this category ends with it. The moved transactions follow their new category.
        db.execute(delete(TaxRule).where(TaxRule.subject == "category", TaxRule.subject_id == row.id))
        row.archived_at = now()
        db.commit()

    def save_rule(db, profile_id, body, rule_id=None):
        find_category(db, profile_id, body.category_id, assignable=True)
        value = normalize(body.phrase)
        filters = body.model_dump(include={"account_id", "minimum", "maximum", "flag_review"}, exclude_none=True)
        if not filters.get("flag_review"):
            filters.pop("flag_review", None)
        criteria = {key: val for key, val in filters.items() if key != "flag_review"}
        if body.match == "any":
            if not criteria:
                raise HTTPException(422, "Choose an account or amount")
            value = "account-or-amount"
        elif not value:
            raise HTTPException(422, "Enter a merchant or keyword")
        if body.minimum is not None and body.maximum is not None and body.minimum > body.maximum:
            raise HTTPException(422, "Minimum amount cannot exceed the maximum")
        if body.account_id:
            account = db.get(Account, body.account_id)
            if not account or account.profile_id != profile_id:
                raise HTTPException(422, "Choose an account from this profile")
        if criteria:
            value += ":" + sha256(json.dumps(criteria, sort_keys=True).encode()).hexdigest()
        existing = db.scalar(select(Rule).where(Rule.profile_id == profile_id,
                            Rule.normalized == value, Rule.match == body.match))
        if existing and existing.id != rule_id:
            raise HTTPException(409, "A rule already matches this text")
        row = db.scalar(select(Rule).where(Rule.profile_id == profile_id, Rule.id == rule_id)) if rule_id else None
        if rule_id and not row:
            raise HTTPException(404, "Rule not found")
        if not row:
            row = Rule(profile_id=profile_id)
            db.add(row)
        row.normalized, row.filters = value, filters or None
        for key, field in body.model_dump(include={"phrase", "match", "category_id", "priority", "enabled"}).items():
            setattr(row, key, field)
        db.commit()
        return rule_json(row)

    @app.post(prefix + "/rules", status_code=201)
    def create_rule(profile_id: str, body: RuleInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        return save_rule(db, profile_id, body)

    @app.put(prefix + "/rules/{rule_id}")
    def update_rule(profile_id: str, rule_id: str, body: RuleInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        return save_rule(db, profile_id, body, rule_id)

    @app.delete(prefix + "/rules/{rule_id}", status_code=204)
    def delete_rule(profile_id: str, rule_id: str, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        row = db.scalar(select(Rule).where(Rule.profile_id == profile_id, Rule.id == rule_id))
        if row:
            db.delete(row)
        db.commit()

    @app.post(prefix + "/rules/apply")
    def apply_rules(profile_id: str, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        rules = profile_rules(db, profile_id)
        choices = provider_categories(db, profile_id)
        changed = 0
        for row in db.scalars(select(Transaction).where(Transaction.profile_id == profile_id,
                             Transaction.category_source != "manual").execution_options(yield_per=200)):
            previous = row.category_id
            classify(row, rules, choices)
            changed += previous != row.category_id
        db.commit()
        return {"changed": changed}


    def rule_candidates(profile_id, rule_id, db):
        rule = db.get(Rule, rule_id)
        if not rule or rule.profile_id != profile_id:
            raise HTTPException(404, "Rule not found")
        find_category(db, profile_id, rule.category_id, assignable=True)
        matches = [row for row in db.scalars(select(Transaction).where(
            Transaction.profile_id == profile_id, Transaction.category_source != "manual",
            ~Transaction.splits.any()).order_by(Transaction.date.desc(), Transaction.id))
            if rule_matches(rule, row) and (row.category_id != rule.category_id
                                            or ((rule.filters or {}).get("flag_review") and row.review_status is None))]
        state = [rule_json(rule), [(row.id, row.category_id, row.review_status, row.amount) for row in matches]]
        token = sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
        return rule, matches, token

    @app.get(prefix + "/rules/{rule_id}/preview")
    def preview_rule(profile_id: str, rule_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        rule, matches, token = rule_candidates(profile_id, rule_id, db)
        return {"preview": token, "count": len(matches), "categoryId": rule.category_id,
                "rows": [transaction_json(row, include_import_details=True) for row in matches[:15]]}

    @app.post(prefix + "/rules/{rule_id}/apply")
    def apply_rule(profile_id: str, rule_id: str, body: RuleApply, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        rule, matches, token = rule_candidates(profile_id, rule_id, db)
        if body.preview != token:
            raise HTTPException(409, "The matching transactions changed. Preview the rule again.")
        for row in matches:
            row.category_id, row.category_source, row.category_reason = rule.category_id, "rule", rule.phrase or "Account or amount"
            if (rule.filters or {}).get("flag_review") and row.review_status is None:
                row.review_status = "needs_review"
        db.commit()
        return {"changed": len(matches)}
