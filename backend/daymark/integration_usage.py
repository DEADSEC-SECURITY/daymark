"""Daily counters without request bodies, credentials, or network identifiers."""

import logging
from datetime import timedelta, timezone

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from .db import IntegrationUsage, now

logger = logging.getLogger(__name__)
RETENTION_DAYS = 95


def record_usage(db, source, credential_id):
    at = now()
    insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
    row = insert(IntegrationUsage).values(source=source, credential_id=credential_id, day=at.date(), calls=1, last_at=at)
    try:
        db.execute(row.on_conflict_do_update(
            index_elements=[IntegrationUsage.source, IntegrationUsage.credential_id, IntegrationUsage.day],
            set_={"calls": IntegrationUsage.calls + 1,
                  "last_at": case((IntegrationUsage.last_at < at, at), else_=IntegrationUsage.last_at)},
        ))
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.warning("Could not record integration usage for %s", source)


def usage_by_id(db, source, credential_ids):
    today = now().date()
    window = case((IntegrationUsage.day >= today - timedelta(days=29), IntegrationUsage.calls), else_=0)
    rows = db.execute(select(IntegrationUsage.credential_id, func.sum(window), func.max(IntegrationUsage.last_at))
                      .where(IntegrationUsage.source == source, IntegrationUsage.credential_id.in_(credential_ids))
                      .group_by(IntegrationUsage.credential_id))
    return {key: {"calls30d": calls, "lastUsedAt": last.replace(tzinfo=timezone.utc) if last.tzinfo is None else last}
            for key, calls, last in rows}


EMPTY_USAGE = {"calls30d": 0, "lastUsedAt": None}
