from datetime import date, timedelta

from celery import Celery
from celery.schedules import crontab
from sqlalchemy import delete, select

from .account_email import deliver_account_emails
from .ai_categorization import run_suggestions
from .ai_providers import structured_output
from .config import get_settings
from .db import BankItem, BrowserSession, IntegrationUsage, LinkSession, now, session_factory
from .bank_connections import connection_sources, sync_connection
from .integration_usage import RETENTION_DAYS
from .manual_holdings import refresh_scheduled_quotes
from .market_credentials import finnhub_key
from .market_research import MARKET_ZONE, RESEARCH_ZONE, company_cache
from .notifications import deliver_notifications
from .plaid import Plaid
from .portfolio import held_research_instruments
from .push import deliver_push
from .receipt_storage import ReceiptStorage, clean_receipt_objects
from .runtime_integrations import provider_value

settings = get_settings()
factory = session_factory(settings.database_url)
plaid = Plaid(settings, factory=factory)
receipt_storage = ReceiptStorage.from_settings(settings)
celery = Celery("daymark", broker=settings.broker_url.get_secret_value() if settings.broker_url else None)
celery.conf.update(
    task_ignore_result=True, task_serializer="json", accept_content=["json"],
    task_acks_late=True, task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1, timezone=RESEARCH_ZONE,
    beat_schedule={
        "daymark-due-items": {"task": "daymark.sweep", "schedule": 900.0},
        "daymark-company-research": {"task": "daymark.refresh_held_research", "schedule": crontab(hour=0, minute=0)},
        "daymark-market-quotes": {"task": "daymark.refresh_market_quotes", "schedule": 14400.0},
        "daymark-notifications": {"task": "daymark.deliver_notifications", "schedule": 3600.0},
        "daymark-account-email": {"task": "daymark.deliver_account_emails", "schedule": 60.0},
        "daymark-ai-suggestions": {"task": "daymark.ai_suggestions", "schedule": 120.0, "options": {"expires": 115}},
    },
)


@celery.task(name="daymark.sync", autoretry_for=(OSError,), retry_backoff=True, max_retries=3)
def sync(item_id):
    return sync_connection(factory, plaid, item_id)


@celery.task(name="daymark.ai_suggestions", ignore_result=True)
def ai_suggestions():
    run_suggestions(factory, settings, structured_output)


@celery.task(name="daymark.refresh_market_quotes")
def refresh_market_quotes():
    with factory() as db:
        key = finnhub_key(db, settings)
        crypto_key = provider_value(db, settings, "coingecko_api_key")
    refresh_scheduled_quotes(factory, key, crypto_key)


@celery.task(name="daymark.refresh_held_research")
def refresh_held_research():
    with factory() as db:
        if not finnhub_key(db, settings):
            return
        instruments = held_research_instruments(db)
    night = now().astimezone(MARKET_ZONE).date().isoformat()
    for symbol, currency in sorted(instruments):
        refresh_company.delay(symbol, currency, night)


@celery.task(name="daymark.refresh_company", rate_limit="3/m")
def refresh_company(symbol, currency, night):
    with factory() as db:
        key = finnhub_key(db, settings)
        if key:
            company_cache(db, symbol, currency, key, nightly=date.fromisoformat(night))


@celery.task(name="daymark.deliver_notifications")
def notify():
    deliver_notifications(factory, settings)
    deliver_push(factory, settings)


@celery.task(name="daymark.deliver_account_emails")
def account_email():
    deliver_account_emails(factory, settings)


@celery.task(name="daymark.sweep")
def sweep():
    with factory.begin() as db:
        ids = list(db.scalars(select(BankItem.id).where(
            BankItem.environment.in_(connection_sources(settings)), BankItem.next_sync_at <= now(),
            BankItem.status.not_in(("reconnect", "disconnected")),
        ).order_by(BankItem.next_sync_at).limit(200)))
        db.execute(delete(BrowserSession).where(BrowserSession.expires_at <= now()))
        db.execute(delete(LinkSession).where(LinkSession.expires_at <= now()))
        db.execute(delete(IntegrationUsage).where(IntegrationUsage.day < now().date() - timedelta(days=RETENTION_DAYS)))
    for item_id in ids:
        sync.delay(item_id)
    if receipt_storage is not None:
        clean_receipt_objects(factory, receipt_storage)
