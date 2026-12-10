from collections import Counter
from datetime import timedelta
from hashlib import sha256
import logging

import httpx
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import lazyload

from .db import BankItem, NotificationPreferences, PersonalDebt, Profile, User, Warranty, now
from .debt_interest import debt_totals
from .reimbursements import list_reimbursements
from .recurring import list_series, match_payments
from .security import require_profile


logger = logging.getLogger(__name__)
LABELS = {
    "warranty": "Warranty expiring", "return": "Return window closing", "debt": "Debt due",
    "recurring": "Recurring charge", "price": "Recurring amount changed", "reimbursement": "Reimbursement open",
    "connection": "Bank connection needs attention",
}


class NotificationInput(BaseModel):
    digest: bool
    alerts: bool


def profile_alerts(db, profile_id, today):
    items = []

    def add(kind, key, title, path, due=None, urgent=False):
        items.append({"id": f"{kind}/{key}", "type": kind, "label": LABELS[kind], "title": title,
                      "path": path, "due": due, "urgent": urgent})

    week = today + timedelta(days=7)
    for warranty in db.scalars(select(Warranty).options(lazyload(Warranty.files)).where(
        Warranty.profile_id == profile_id,
        or_(Warranty.expires_on.between(today, today + timedelta(days=90)), Warranty.return_by.between(today, week)),
    )):
        if warranty.expires_on and today <= warranty.expires_on <= today + timedelta(days=90):
            due = warranty.expires_on
            add("warranty", f"{warranty.id}/{due}", warranty.name, "/warranties", due, due <= week)
        if warranty.return_by and today <= warranty.return_by <= week:
            due = warranty.return_by
            add("return", f"{warranty.id}/{due}", warranty.name, "/warranties", due, True)

    for debt in db.scalars(select(PersonalDebt).where(
        PersonalDebt.profile_id == profile_id, PersonalDebt.due_on.between(today - timedelta(days=30), week),
    )):
        if debt_totals(debt, today)["outstanding"] > 0:
            add("debt", f"{debt.id}/{debt.due_on}", debt.counterparty, "/debts", debt.due_on, True)

    recurring = match_payments(db, profile_id, list_series(db, profile_id), today - timedelta(days=7), week, today)
    for event in recurring:
        due = event["date"]
        if event["payment"] and event["payment"]["price_changed"]:
            add("price", event["payment"]["id"], event["name"], "/recurring", due, True)
        elif due >= today and event["amount"] < 0 and event["payment_status"] in {"awaiting", "upcoming"}:
            add("recurring", f"{event['id']}/{due}", event["name"], "/recurring", due, due <= today + timedelta(days=1))

    for entry in list_reimbursements(db, profile_id):
        if entry["remaining"] > 0:
            add("reimbursement", entry["id"], entry["person"], "/transactions")

    for item in db.scalars(select(BankItem).where(BankItem.profile_id == profile_id, BankItem.status == "reconnect")):
        add("connection", item.id, item.institution, "/accounts", urgent=True)

    return sorted(items, key=lambda row: (not row["urgent"], row["due"] or today, row["label"], row["id"]))


def mount_notifications(app, Database, ReadUser, WriteUser, settings):
    path = "/api/profiles/{profile_id}/notifications"

    @app.get(path)
    def notifications(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        row = db.get(NotificationPreferences, profile_id)
        return {"items": profile_alerts(db, profile_id, now().date()),
                "emailAvailable": settings.notification_email_available and bool(user.email),
                "digest": bool(row and row.digest_enabled), "alerts": bool(row and row.alerts_enabled)}

    @app.put(path, status_code=204)
    def configure(profile_id: str, body: NotificationInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        if (body.digest or body.alerts) and not (settings.notification_email_available and user.email):
            raise HTTPException(409, "Email delivery needs Brevo, a worker, and a verified sign-in address.")
        row = db.get(NotificationPreferences, profile_id, with_for_update=True)
        if row is None:
            row = NotificationPreferences(profile_id=profile_id)
            db.add(row)
        row.digest_enabled, row.alerts_enabled = body.digest, body.alerts
        db.commit()


def deliver_notifications(factory, settings):
    if not settings.notification_email_available:
        return
    today = now().date()
    with factory() as db:
        ids = list(db.scalars(select(NotificationPreferences.profile_id).where(
            or_(NotificationPreferences.digest_enabled.is_(True), NotificationPreferences.alerts_enabled.is_(True)),
        ).order_by(NotificationPreferences.profile_id)))
    with httpx.Client(timeout=10, trust_env=False) as http:
        for profile_id in ids:
            try:
                with factory.begin() as db:
                    row = db.get(NotificationPreferences, profile_id, with_for_update=True)
                    email = db.scalar(select(User.email).join(Profile, Profile.owner_id == User.id)
                                      .where(Profile.id == profile_id))
                    if not row or not email or not (row.digest_enabled or row.alerts_enabled):
                        continue
                    items = profile_alerts(db, profile_id, today)
                    urgent = [item for item in items if item["urgent"]]
                    new_alerts = [item for item in urgent if item["id"] not in row.sent_alerts]
                    digest_due = row.digest_enabled and (
                        row.last_digest_on is None or (today - row.last_digest_on).days >= 7)
                    selected = items if digest_due else new_alerts if row.alerts_enabled else []
                    if selected:
                        counts = Counter(item["label"] for item in selected)
                        body = "\n".join(f"{label}: {count}" for label, count in sorted(counts.items()))
                        key = sha256("|".join([profile_id, str(today), *sorted(item["id"] for item in selected)])
                                     .encode()).hexdigest()
                        response = http.post("https://api.brevo.com/v3/smtp/email", headers={
                            "api-key": settings.brevo_api_key.get_secret_value(),
                        }, json={
                            "sender": {"name": "Daymark", "email": settings.brevo_sender_email},
                            "to": [{"email": email}], "subject": "Your Daymark digest" if digest_due else "Daymark alerts",
                            "textContent": body + "\n\nOpen Daymark to review: " + settings.origin + "/settings/notifications",
                            "headers": {"IdempotencyKey": key},
                        })
                        response.raise_for_status()
                    if digest_due:
                        row.last_digest_on = today
                    if row.alerts_enabled:
                        row.sent_alerts = [item["id"] for item in urgent]
            except httpx.HTTPError:
                logger.warning("Brevo did not accept a Daymark notification")
