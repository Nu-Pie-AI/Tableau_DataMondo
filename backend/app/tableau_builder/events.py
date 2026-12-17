"""DataMondo deletion events (docs/spec.md section 10)."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.models import AiUsage
from app.tableau_builder.models import (
    ChatMessage,
    Dashboard,
    DashboardFile,
    DashboardShare,
    DashboardVersion,
    Dataset,
    DesignTemplate,
    Person,
)
from app.tableau_builder.storage import Storage

# Every table with org_id. Children before parents, so foreign keys never block the delete.
ORG_TABLES = [
    ChatMessage, DashboardVersion, DashboardShare, DashboardFile, Dashboard, Dataset, Person,
    DesignTemplate, AiUsage,
]  # fmt: skip


async def delete_organization(
    factory: async_sessionmaker[AsyncSession], storage: Storage, org_id: uuid.UUID
) -> None:
    async with factory() as session, session.begin():
        for table in ORG_TABLES:
            await session.execute(delete(table).where(table.org_id == org_id))
    storage.remove(storage.org_dir(org_id))


async def forget_user(
    factory: async_sessionmaker[AsyncSession], storage: Storage, user_id: uuid.UUID
) -> None:
    """Delete the person's dashboards and data files, the shares naming them and their name.
    Colleagues' copies of their dashboards stay: each has its own data file."""
    async with factory() as session, session.begin():
        datasets = (
            await session.execute(
                select(Dataset.id, Dataset.org_id).where(Dataset.owner_user_id == user_id)
            )
        ).all()
        dashboards = (
            await session.execute(
                select(Dashboard.id, Dashboard.org_id).where(Dashboard.owner_user_id == user_id)
            )
        ).all()
        ids = [d.id for d in dashboards]
        if ids:
            await session.execute(delete(ChatMessage).where(ChatMessage.dashboard_id.in_(ids)))
            await session.execute(
                delete(DashboardVersion).where(DashboardVersion.dashboard_id.in_(ids))
            )
            await session.execute(
                delete(DashboardShare).where(DashboardShare.dashboard_id.in_(ids))
            )
            await session.execute(delete(DashboardFile).where(DashboardFile.dashboard_id.in_(ids)))
            await session.execute(delete(Dashboard).where(Dashboard.id.in_(ids)))
        # Their files go too, so links from colleagues' dashboards to them go first.
        if datasets:
            await session.execute(
                delete(DashboardFile).where(DashboardFile.dataset_id.in_([d.id for d in datasets]))
            )
        await session.execute(delete(Dataset).where(Dataset.owner_user_id == user_id))
        await session.execute(delete(DashboardShare).where(DashboardShare.user_id == user_id))
        await session.execute(delete(Person).where(Person.user_id == user_id))
        await session.execute(
            update(AiUsage).where(AiUsage.user_id == user_id).values(user_id=None)
        )
    for dashboard in dashboards:
        storage.remove(storage.export_dir(dashboard.org_id, dashboard.id))
    for dataset in datasets:
        storage.remove(storage.dataset_dir(dataset.org_id, dataset.id))
    # Pieces of uploads they never finished, in any organization.
    for unfinished in storage.root.glob(f"org/*/uploads/{user_id}"):
        storage.remove(unfinished)
