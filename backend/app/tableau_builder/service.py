"""Tableau Builder rules (docs/spec.md section 4). Every query is scoped to the viewer's
organization and, since dashboards are private in v1, to the viewer."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Viewer
from app.core.ai_step import run_ai_step
from app.core.config import Settings
from app.core.exceptions import AppException
from app.tableau_builder import ai, ingest, ops, query, rules
from app.tableau_builder.models import ChatMessage, Dashboard, DashboardVersion, Dataset
from app.tableau_builder.profile import profile_parquet
from app.tableau_builder.spec import Spec
from app.tableau_builder.storage import Storage
from app.tableau_builder.tableau import build

log = logging.getLogger(__name__)

KEEP_UPLOADS = dt.timedelta(days=30)
PARQUET = "data.parquet"


# ---- Views ---------------------------------------------------------------------------------


def dataset_view(dataset: Dataset) -> dict[str, Any]:
    return {
        "id": str(dataset.id),
        "file_name": dataset.file_name,
        "sheet": dataset.sheet,
        "sheets": dataset.sheets,
        "row_count": dataset.row_count,
        "profile": dataset.profile,
    }


def dashboard_view(dashboard: Dashboard, dataset: Dataset, spec: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(dashboard.id),
        "title": dashboard.title,
        "version": dashboard.current_version,
        "latest_version": dashboard.latest_version,
        "can_undo": dashboard.current_version > 1,
        "can_redo": dashboard.current_version < dashboard.latest_version,
        "spec": spec,
        "dataset": dataset_view(dataset),
        "updated_at": dashboard.updated_at.isoformat() if dashboard.updated_at else None,
    }


# ---- Loading -------------------------------------------------------------------------------


async def load(
    session: AsyncSession, viewer: Viewer, dashboard_id: uuid.UUID, *, lock: bool = False
) -> tuple[Dashboard, Dataset]:
    stmt = select(Dashboard).where(
        Dashboard.id == dashboard_id,
        Dashboard.org_id == viewer.org_id,
        Dashboard.owner_user_id == viewer.user_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    dashboard = await session.scalar(stmt)
    if dashboard is None:
        raise AppException("dashboard_not_found", "This dashboard doesn't exist.", 404)
    dataset = await session.scalar(
        select(Dataset).where(Dataset.id == dashboard.dataset_id, Dataset.org_id == viewer.org_id)
    )
    if dataset is None:  # pragma: no cover: foreign key
        raise AppException("dataset_not_found", "This file doesn't exist any more.", 404)
    return dashboard, dataset


async def spec_of(session: AsyncSession, dashboard: Dashboard, version: int | None = None) -> Spec:
    row = await session.scalar(
        select(DashboardVersion).where(
            DashboardVersion.dashboard_id == dashboard.id,
            DashboardVersion.org_id == dashboard.org_id,
            DashboardVersion.version == (version or dashboard.current_version),
        )
    )
    if row is None:  # pragma: no cover
        raise AppException("dashboard_not_found", "This dashboard version doesn't exist.", 404)
    return Spec.model_validate(row.spec)


def parquet_path(storage: Storage, dataset: Dataset) -> Path:
    return storage.absolute(dataset.storage_path) / PARQUET


# ---- Upload --------------------------------------------------------------------------------


async def create_dataset(
    session: AsyncSession,
    viewer: Viewer,
    storage: Storage,
    data: bytes,
    file_name: str,
    sheet: str | None,
    first_spec: Any = None,
) -> dict[str, Any]:
    """Read, profile and store an upload, then build its first dashboard.

    ``first_spec(profile, dataset_id, file_name)`` answers ``(spec, source)``; by default the
    rule-based dashboard.
    """
    name = (file_name or "").strip().replace("\\", "/").rsplit("/", 1)[-1][:255] or "upload.csv"
    ext = ingest.extension_of(name)
    dataset_id = uuid.uuid4()
    folder = storage.dataset_dir(viewer.org_id, dataset_id)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"source{ext}").write_bytes(data)
        read = await asyncio.to_thread(ingest.to_parquet, data, name, folder / PARQUET, sheet)
        profile = await asyncio.to_thread(profile_parquet, folder / PARQUET)
        if first_spec is None:
            spec, source = rules.build(profile, str(dataset_id), name), "rules"
        else:
            spec, source = await first_spec(profile, str(dataset_id), name)
    except BaseException:
        storage.remove(folder)
        raise

    now = dt.datetime.now(dt.UTC)
    dataset = Dataset(
        id=dataset_id,
        org_id=viewer.org_id,
        owner_user_id=viewer.user_id,
        file_name=name,
        sheet=read.sheet,
        sheets=read.sheets,
        size_bytes=len(data),
        row_count=read.rows,
        profile=profile,
        storage_path=storage.relative(folder),
        expires_at=now + KEEP_UPLOADS,
    )
    dashboard = Dashboard(
        id=uuid.uuid4(),
        org_id=viewer.org_id,
        owner_user_id=viewer.user_id,
        dataset_id=dataset_id,
        title=spec.title,
        current_version=1,
        latest_version=1,
        updated_at=now,
    )
    session.add(dataset)
    await session.flush()
    session.add(dashboard)
    await session.flush()
    spec_json = spec.model_dump(mode="json")
    session.add(
        DashboardVersion(
            org_id=viewer.org_id,
            dashboard_id=dashboard.id,
            version=1,
            spec=spec_json,
            source=source,
            user_id=viewer.user_id,
        )
    )
    await session.flush()
    return {
        "dataset": dataset_view(dataset),
        "dashboard": dashboard_view(dashboard, dataset, spec_json),
    }


def ai_first_spec(
    session: AsyncSession, viewer: Viewer, platform: Any, settings: Settings, model: str | None
):
    """The first dashboard from the AI step, or the rule-based one when the AI can't help."""

    async def first(profile: dict[str, Any], dataset_id: str, file_name: str):
        spec = await run_ai_step(
            session, viewer, platform, ai.create_step(profile, dataset_id),
            ai.create_text(profile, file_name), model=model, settings=settings,
        )  # fmt: skip
        if spec is not None:
            return spec, "ai_create"
        return rules.build(profile, dataset_id, file_name), "rules"

    return first


# ---- Reading -------------------------------------------------------------------------------


async def list_dashboards(session: AsyncSession, viewer: Viewer) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(Dashboard, Dataset.file_name)
        .join(Dataset, Dataset.id == Dashboard.dataset_id)
        .where(Dashboard.org_id == viewer.org_id, Dashboard.owner_user_id == viewer.user_id)
        .order_by(Dashboard.updated_at.desc())
        .limit(200)
    )
    return [
        {
            "id": str(d.id),
            "title": d.title,
            "file_name": file_name,
            "updated_at": d.updated_at.isoformat(),
        }
        for d, file_name in rows
    ]


async def get_dashboard(
    session: AsyncSession, viewer: Viewer, dashboard_id: uuid.UUID
) -> dict[str, Any]:
    dashboard, dataset = await load(session, viewer, dashboard_id)
    spec = await spec_of(session, dashboard)
    return dashboard_view(dashboard, dataset, spec.model_dump(mode="json"))


async def dashboard_data(
    session: AsyncSession, viewer: Viewer, storage: Storage, dashboard_id: uuid.UUID
) -> dict[str, Any]:
    dashboard, dataset = await load(session, viewer, dashboard_id)
    spec = await spec_of(session, dashboard)
    charts = await asyncio.to_thread(
        query.dashboard_data, spec, dataset.profile, parquet_path(storage, dataset)
    )
    return {"version": dashboard.current_version, "charts": charts}


# ---- Changing ------------------------------------------------------------------------------


async def save_version(
    session: AsyncSession, viewer: Viewer, dashboard: Dashboard, spec: Spec, source: str
) -> None:
    """A new version after the current one; versions above it (undone edits) are dropped."""
    await session.execute(
        delete(DashboardVersion).where(
            DashboardVersion.dashboard_id == dashboard.id,
            DashboardVersion.version > dashboard.current_version,
        )
    )
    version = dashboard.current_version + 1
    session.add(
        DashboardVersion(
            org_id=viewer.org_id,
            dashboard_id=dashboard.id,
            version=version,
            spec=spec.model_dump(mode="json"),
            source=source,
            user_id=viewer.user_id,
        )
    )
    dashboard.current_version = version
    dashboard.latest_version = version
    dashboard.title = spec.title
    dashboard.updated_at = dt.datetime.now(dt.UTC)
    await session.flush()


def check_base(dashboard: Dashboard, base_version: int) -> None:
    if base_version != dashboard.current_version:
        raise AppException(
            "version_conflict",
            "This dashboard changed in another window. Reload to see the latest version.",
            409,
        )


async def apply_ops(
    session: AsyncSession,
    viewer: Viewer,
    dashboard_id: uuid.UUID,
    raw_ops: Any,
    base_version: int,
) -> dict[str, Any]:
    """Click edits: operations from the screen, no AI."""
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True)
    check_base(dashboard, base_version)
    parsed, problems = ops.parse_ops(raw_ops)
    if not problems:
        current = await spec_of(session, dashboard)
        new, problems = ops.apply(current, parsed, dataset.profile)
    if problems:
        raise AppException(
            "invalid_edit", "That change doesn't fit this chart: " + "; ".join(problems[:3]), 422
        )
    assert new is not None
    await save_version(session, viewer, dashboard, new, "click")
    return dashboard_view(dashboard, dataset, new.model_dump(mode="json"))


MAX_MESSAGE = 1000
CHAT_FAILED = "I couldn't make that change. Try the chart menu."
CHAT_UNAVAILABLE = (
    "Chat isn't available right now. You can still change charts with the chart menu."
)


async def chat(
    session: AsyncSession,
    viewer: Viewer,
    platform: Any,
    settings: Settings,
    dashboard_id: uuid.UUID,
    message: str,
    chart_id: str | None,
    base_version: int,
    model: str | None,
) -> dict[str, Any]:
    """A chat edit (docs/spec.md section 7): the AI answers operations, code checks them."""
    message = message.strip()
    if not 1 <= len(message) <= MAX_MESSAGE:
        raise AppException("message_length", f"Write between 1 and {MAX_MESSAGE} characters.", 422)
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True)
    check_base(dashboard, base_version)
    current = await spec_of(session, dashboard)
    if chart_id is not None and current.chart(chart_id) is None:
        chart_id = None
    session.add(ChatMessage(org_id=viewer.org_id, dashboard_id=dashboard.id,
                            user_id=viewer.user_id, role="person", text=message))  # fmt: skip
    can_ask = await ai.can_ask(platform, viewer)
    answer = None
    if can_ask:
        answer = await run_ai_step(
            session, viewer, platform, ai.edit_step(current, dataset.profile),
            ai.edit_text(current, dataset.profile, message, chart_id),
            model=model, settings=settings,
        )  # fmt: skip
    changed = answer is not None and answer.spec is not None
    if answer is None:
        reply = CHAT_FAILED if can_ask else CHAT_UNAVAILABLE
    else:
        reply = answer.reply
    spec = current
    if changed:
        assert answer is not None and answer.spec is not None
        spec = answer.spec
        await save_version(session, viewer, dashboard, spec, "chat")
    session.add(ChatMessage(org_id=viewer.org_id, dashboard_id=dashboard.id, user_id=None,
                            role="agent", text=reply,
                            version_after=dashboard.current_version))  # fmt: skip
    await session.flush()
    return {
        "reply": reply,
        "changed": changed,
        "dashboard": dashboard_view(dashboard, dataset, spec.model_dump(mode="json")),
    }


async def chat_history(
    session: AsyncSession, viewer: Viewer, dashboard_id: uuid.UUID
) -> list[dict[str, Any]]:
    dashboard, _ = await load(session, viewer, dashboard_id)
    rows = await session.scalars(
        select(ChatMessage)
        .where(ChatMessage.dashboard_id == dashboard.id, ChatMessage.org_id == viewer.org_id)
        .order_by(ChatMessage.id.desc())
        .limit(100)
    )
    return [
        {"role": m.role, "text": m.text, "created_at": m.created_at.isoformat()}
        for m in reversed(list(rows))
    ]


async def move_version(
    session: AsyncSession, viewer: Viewer, dashboard_id: uuid.UUID, step: int
) -> dict[str, Any]:
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True)
    target = dashboard.current_version + step
    if target < 1:
        raise AppException("nothing_to_undo", "There is nothing to undo.", 409)
    if target > dashboard.latest_version:
        raise AppException("nothing_to_redo", "There is nothing to redo.", 409)
    dashboard.current_version = target
    spec = await spec_of(session, dashboard)
    dashboard.title = spec.title
    dashboard.updated_at = dt.datetime.now(dt.UTC)
    await session.flush()
    return dashboard_view(dashboard, dataset, spec.model_dump(mode="json"))


async def export(
    session: AsyncSession, viewer: Viewer, storage: Storage, dashboard_id: uuid.UUID
) -> tuple[Path, str]:
    """The ``.twbx`` of the current version (built once per version) and its download name."""
    dashboard, dataset = await load(session, viewer, dashboard_id)
    spec = await spec_of(session, dashboard)
    target = storage.export_dir(viewer.org_id, dashboard.id) / f"v{dashboard.current_version}.twbx"
    if not target.exists():
        partial = target.with_name(f"{uuid.uuid4().hex}.partial")
        try:
            await asyncio.to_thread(
                build.build_twbx,
                spec,
                dataset.profile,
                parquet_path(storage, dataset),
                dataset.file_name,
                partial,
            )
        except build.ExportFailed:
            partial.unlink(missing_ok=True)
            raise AppException(
                "export_failed",
                "We couldn't build the Tableau file. Try again, or remove the last change.",
                500,
            ) from None
        partial.replace(target)
    return target, f"{build.safe_stem(spec.title)}.twbx"


async def delete_dashboard(
    session: AsyncSession, viewer: Viewer, storage: Storage, dashboard_id: uuid.UUID
) -> None:
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True)
    await session.execute(delete(ChatMessage).where(ChatMessage.dashboard_id == dashboard.id))
    await session.execute(
        delete(DashboardVersion).where(DashboardVersion.dashboard_id == dashboard.id)
    )
    await session.delete(dashboard)
    await session.flush()
    storage.remove(storage.export_dir(viewer.org_id, dashboard.id))
    others = await session.scalar(
        select(func.count()).select_from(Dashboard).where(Dashboard.dataset_id == dataset.id)
    )
    if not others:
        await session.delete(dataset)
        await session.flush()
        storage.remove(storage.absolute(dataset.storage_path))
