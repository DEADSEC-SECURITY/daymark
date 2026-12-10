"""Deliver account notices from the outbox committed with a Daymark sign-in."""

from datetime import timedelta, timezone
import logging

from sqlalchemy import delete, select

from .db import AccountEmail, User, now
from .email_delivery import EmailUnavailable, email_sender, email_transport

logger = logging.getLogger(__name__)


def deliver_account_emails(factory, settings):
    timestamp = now()
    with factory.begin() as db:
        db.execute(delete(AccountEmail).where(AccountEmail.created_at <= timestamp - timedelta(days=1)))
        transport = email_transport(db, settings)
        if transport is None:
            return
        ready = list(db.scalars(select(AccountEmail.id).where(AccountEmail.next_attempt_at <= timestamp)
                                .order_by(AccountEmail.next_attempt_at, AccountEmail.id).limit(50)))

    with email_sender(settings, transport) as send:
        for email_id in ready:
            with factory.begin() as db:
                notice = db.scalar(select(AccountEmail).where(
                    AccountEmail.id == email_id, AccountEmail.next_attempt_at <= timestamp,
                ).with_for_update(skip_locked=True))
                if notice is None:
                    continue
                user = db.get(User, notice.user_id)
                if user is None or user.email != notice.recipient:
                    db.delete(notice)
                    continue
                subject = "Welcome to Daymark" if notice.welcome else "New sign-in to Daymark"
                intro = "Your Daymark account was created with this sign-in." if notice.welcome else (
                    "There was a successful sign-in to your Daymark account.")
                occurred = notice.created_at
                if occurred.tzinfo is not None:
                    occurred = occurred.astimezone(timezone.utc)
                occurred = occurred.strftime("%b %d, %Y at %H:%M UTC")
                site = settings.public_origin or settings.origin
                body = (f"{intro}\n\nRegistered email: {notice.recipient}\nSign-in time: {occurred}\n\n"
                        f"If this wasn’t you, open Daymark to protect your sign-in: {site}/sign-in")
                try:
                    send(notice.recipient, subject, body, notice.id)
                except EmailUnavailable:
                    notice.next_attempt_at = now() + timedelta(minutes=10)
                    logger.warning("Account email delivery is temporarily unavailable")
                else:
                    db.delete(notice)
