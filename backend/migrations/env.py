"""Alembic migrations for the agent's own schema only (contract v1, "Database").

Uses DATABASE_URL and DATABASE_SCHEMA from backend/.env. The schema itself is created once by
whoever registers the agent; migrations create tables inside it and keep their version table
there too. ``-x schema=agent_tableau_builder_test`` migrates the test schema instead.
"""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from datamondo_agent_kit.db import alembic_options, create_agent_engine
from sqlalchemy.engine import Connection

import app.tableau_builder.models  # noqa: F401 - registers the feature tables
from app.core.config import Settings
from app.core.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = Settings()
schema = context.get_x_argument(as_dictionary=True).get("schema") or settings.database_schema
target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    # Alembic's own version table lives in the agent schema too; it is not a model.
    return not (type_ == "table" and name == "alembic_version")


def run_migrations_offline() -> None:
    context.configure(
        url="postgresql://offline",
        target_metadata=target_metadata,
        literal_binds=True,
        **alembic_options(schema),
    )
    with context.begin_transaction():
        context.run_migrations()


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_object=include_object,
        **alembic_options(schema),
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    if settings.database_url is None:
        raise RuntimeError("Set DATABASE_URL in backend/.env")
    engine = create_agent_engine(settings.database_url.get_secret_value(), schema)
    async with engine.connect() as connection:
        await connection.run_sync(_run)
        await connection.commit()
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
