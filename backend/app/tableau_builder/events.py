"""DataMondo deletion events (docs/spec.md section 6)."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.models import AiUsage
from app.tableau_builder.models import Note

# Every table with org_id. Children before parents, so foreign keys never block the delete.
ORG_TABLES = [Note, AiUsage]


async def delete_organization(factory: async_sessionmaker[AsyncSession], org_id: uuid.UUID) -> None:
    async with factory() as session, session.begin():
        for table in ORG_TABLES:
            await session.execute(delete(table).where(table.org_id == org_id))


async def forget_user(factory: async_sessionmaker[AsyncSession], user_id: uuid.UUID) -> None:
    """Keep the person's notes for their team, without their name."""
    async with factory() as session, session.begin():
        await session.execute(
            update(Note).where(Note.author_user_id == user_id).values(author_name="Deleted user")
        )
