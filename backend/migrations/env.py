from os import environ

from alembic import context
from sqlalchemy import create_engine

from daymark.config import get_settings
from daymark.db import Base


def database_url():
    return environ.get("DAYMARK_DATABASE_URL") or get_settings().database_url


if context.is_offline_mode():
    context.configure(url=database_url(), target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with create_engine(database_url()).connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=False)
        with context.begin_transaction():
            context.run_migrations()
