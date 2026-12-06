from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import Category, Rule, Transaction, now
from .ledger import category_json, classify, find_category, normalize, profile_rules, provider_categories, rule_json
from .security import require_profile


class CategoryInput(BaseModel):
    name: str = Field(min_length=1, max_length=48)
    parent_id: str | None = None
    kind: Literal["income", "expense", "transfer"] = "expense"
    group: bool = False


class CategoryMove(BaseModel):
    parent_id: str | None = None
    before_id: str | None = None


class RuleInput(BaseModel):
    phrase: str = Field(min_length=1, max_length=80)
    match: Literal["merchant", "phrase"]
    category_id: str
    priority: int = Field(default=10, ge=0, le=100)
    enabled: bool = True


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


def mount_settings_routes(app, Database, WriteUser):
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
                       kind=kind, group=body.group, position=(rows[-1].position + 1 if rows else 0))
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
        for entry in db.scalars(select(Transaction).where(Transaction.profile_id == profile_id, Transaction.category_id == row.id)):
            entry.category_id, entry.category_source, entry.category_reason = replacement, "manual", None
        for rule in db.scalars(select(Rule).where(Rule.profile_id == profile_id, Rule.category_id == row.id)):
            if replacement:
                rule.category_id = replacement
            else:
                db.delete(rule)
        row.archived_at = now()
        db.commit()

    def save_rule(db, profile_id, body, rule_id=None):
        find_category(db, profile_id, body.category_id, assignable=True)
        value = normalize(body.phrase)
        if not value:
            raise HTTPException(422, "Enter a merchant or keyword")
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
        row.normalized = value
        for key, field in body.model_dump().items():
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
