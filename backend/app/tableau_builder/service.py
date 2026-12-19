"""Tableau Builder rules (docs/spec.md sections 2 and 4). Every query is scoped to the viewer's
organization. A dashboard is seen by its owner, the people it is shared with and the
organization's admins; only its owner changes it."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from datamondo_agent_kit import GatewayError
from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Viewer
from app.core.ai_step import run_ai_step
from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.models import AiUsage
from app.tableau_builder import (
    ai,
    combine,
    designs,
    fields,
    findings,
    formula,
    ingest,
    layouts,
    ops,
    query,
    rules,
)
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
from app.tableau_builder.profile import plain, profile_calc, profile_parquet
from app.tableau_builder.spec import (
    FIRST_SOURCE,
    MAX_CHARTS,
    MAX_SOURCES,
    MAX_TITLE,
    Spec,
    next_source_key,
)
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


# ---- AI usage ------------------------------------------------------------------------------

RECENT_USAGE = 20


def new_usage(session: AsyncSession) -> set[AiUsage]:
    """The usage rows ``run_ai_step`` added and not yet saved."""
    return {o for o in session.new if isinstance(o, AiUsage)}


def spent(rows: set[AiUsage] | list[AiUsage], item_id: uuid.UUID | None = None) -> dict[str, Any]:
    """Tags the rows with the dashboard they were for; what they used, in total."""
    for row in rows:
        if item_id is not None:
            row.item_id = item_id
    models = sorted({r.model for r in rows})
    return {
        "calls": len(rows),
        "input_tokens": sum(r.input_tokens or 0 for r in rows),
        "output_tokens": sum(r.output_tokens or 0 for r in rows),
        "models": models,
    }


STEP_LABELS = {"dashboard_create": "First dashboard", "dashboard_edit": "Chat edit",
               "dashboard_summary": "AI summary"}  # fmt: skip


async def dashboard_usage(
    session: AsyncSession, viewer: Viewer, dashboard_id: uuid.UUID
) -> dict[str, Any]:
    """The AI tokens a dashboard used: totals and the latest calls. The owner and admins."""
    dashboard, _ = await load(session, viewer, dashboard_id)
    if dashboard.owner_user_id != viewer.user_id and not viewer.is_admin:
        raise AppException("dashboard_not_found", "This dashboard doesn't exist.", 404)
    rows = (
        await session.scalars(
            select(AiUsage)
            .where(AiUsage.org_id == viewer.org_id, AiUsage.item_id == dashboard.id)
            .order_by(AiUsage.created_at.desc(), AiUsage.id.desc())
        )
    ).all()
    return {
        "total": spent(list(rows)),
        "recent": [
            {
                "step": STEP_LABELS.get(r.step, r.step),
                "model": r.model,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "ok": r.ok,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows[:RECENT_USAGE]
        ],
    }


FORMER_MEMBER = "Former member"


def dashboard_view(
    dashboard: Dashboard,
    dataset: Dataset,
    spec: dict[str, Any],
    *,
    viewer: Viewer,
    owner_name: str = FORMER_MEMBER,
    sharing: dict[str, Any] | None = None,
    sources: list[DataSource] | None = None,
) -> dict[str, Any]:
    mine = dashboard.owner_user_id == viewer.user_id
    sources = sources or [DataSource(FIRST_SOURCE, dataset)]
    # Each file's fields as the dashboard shows them: calculated fields added, settings applied.
    shown = fields.effective(Spec.model_validate(spec), profiles_of(sources))
    for profile in shown.values():
        for col in profile["columns"]:
            col.pop("sql", None)
    return {
        "id": str(dashboard.id),
        "title": dashboard.title,
        "version": dashboard.current_version,
        "latest_version": dashboard.latest_version,
        "can_undo": mine and dashboard.current_version > 1,
        "can_redo": mine and dashboard.current_version < dashboard.latest_version,
        "spec": spec,
        "owner": {"user_id": str(dashboard.owner_user_id), "name": owner_name},
        "access": {"edit": mine, "delete": mine or viewer.is_admin, "share": mine},
        "sharing": sharing if mine else None,
        "dataset": dataset_view(dataset),
        # Every data file, each its own data source; the first is "dataset" above.
        "sources": [
            {"key": s.key, **dataset_view(s.dataset), "profile": shown[s.key]} for s in sources
        ],  # fmt: skip
        "updated_at": dashboard.updated_at.isoformat() if dashboard.updated_at else None,
    }


async def names(
    session: AsyncSession, org_id: uuid.UUID, user_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Names DataMondo gave these people; someone no longer known is "Former member"."""
    known: dict[uuid.UUID, str] = {}
    if user_ids:
        rows = await session.execute(
            select(Person.user_id, Person.name).where(
                Person.org_id == org_id, Person.user_id.in_(user_ids)
            )
        )
        known = {user_id: name for user_id, name in rows}
    return {user_id: known.get(user_id, FORMER_MEMBER) for user_id in user_ids}


async def learn_names(
    session: AsyncSession, platform: Any, viewer: Viewer, user_ids: set[uuid.UUID]
) -> None:
    """Ask DataMondo's member directory for the names of people this agent doesn't know yet
    (someone who made a dashboard without a name on their pass, say), and keep them. When the
    directory can't answer, they stay unknown."""
    known = set(
        await session.scalars(
            select(Person.user_id).where(
                Person.org_id == viewer.org_id, Person.user_id.in_(user_ids)
            )
        )
    ) if user_ids else set()  # fmt: skip
    unknown = sorted(user_ids - known, key=str)
    found: dict[uuid.UUID, str | None] = {}
    for start in range(0, len(unknown), 20):
        chunk = [str(u) for u in unknown[start : start + 20]]
        try:
            members = await platform.list_members(viewer.agent_pass, ids=chunk)
        except GatewayError as exc:
            log.warning("names: member directory unavailable (%s)", exc.code)
            return
        found.update({uuid.UUID(m.user_id): m.display_name for m in members})
    await remember(session, viewer.org_id, found)


async def remember(
    session: AsyncSession, org_id: uuid.UUID, people: dict[uuid.UUID, str | None]
) -> None:
    """Keep the names DataMondo gave (the pass's name, or the member directory's)."""
    rows = [
        {"org_id": org_id, "user_id": user_id, "name": name.strip()[:200]}
        for user_id, name in people.items()
        if name and name.strip()
    ]
    if rows:
        stmt = insert(Person).values(rows)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Person.org_id, Person.user_id],
                set_={"name": stmt.excluded.name, "updated_at": func.now()},
            )
        )


async def sharing_of(session: AsyncSession, dashboard: Dashboard) -> dict[str, Any]:
    ids = set(
        await session.scalars(
            select(DashboardShare.user_id).where(
                DashboardShare.dashboard_id == dashboard.id,
                DashboardShare.org_id == dashboard.org_id,
            )
        )
    )
    known = await names(session, dashboard.org_id, ids)
    people = sorted(
        ({"user_id": str(i), "name": n} for i, n in known.items()), key=lambda p: p["name"]
    )
    return {"org": dashboard.shared_with_org, "people": people}


async def view(
    session: AsyncSession,
    viewer: Viewer,
    dashboard: Dashboard,
    dataset: Dataset,
    spec: dict[str, Any] | Spec,
) -> dict[str, Any]:
    """The dashboard as the screen gets it: with its owner's name, what the viewer may do, and
    (for the owner) who it is shared with."""
    if isinstance(spec, Spec):
        spec = spec.model_dump(mode="json")
    owner = await names(session, dashboard.org_id, {dashboard.owner_user_id})
    sharing = (
        await sharing_of(session, dashboard) if dashboard.owner_user_id == viewer.user_id else None
    )
    return dashboard_view(
        dashboard, dataset, spec, viewer=viewer,
        owner_name=owner[dashboard.owner_user_id], sharing=sharing,
        sources=await sources_of(session, dashboard, dataset),
    )  # fmt: skip


# ---- Loading -------------------------------------------------------------------------------


def visible(viewer: Viewer) -> Any:
    """The dashboards this person sees: their own, those shared with them or with everyone,
    and, for an admin, all of the organization's."""
    if viewer.is_admin:
        return Dashboard.org_id == viewer.org_id
    shared_with_me = (
        select(DashboardShare.id)
        .where(
            DashboardShare.dashboard_id == Dashboard.id,
            DashboardShare.org_id == viewer.org_id,
            DashboardShare.user_id == viewer.user_id,
        )
        .exists()
    )
    return (Dashboard.org_id == viewer.org_id) & or_(
        Dashboard.owner_user_id == viewer.user_id, Dashboard.shared_with_org, shared_with_me
    )


async def load(
    session: AsyncSession,
    viewer: Viewer,
    dashboard_id: uuid.UUID,
    *,
    lock: bool = False,
    need: str = "view",
) -> tuple[Dashboard, Dataset]:
    """The dashboard and its data file, when the person may ``need`` it: view, edit (the
    owner) or delete (the owner or an admin). One they can't see is "not found"."""
    stmt = select(Dashboard).where(Dashboard.id == dashboard_id, visible(viewer))
    if lock:
        stmt = stmt.with_for_update()
    dashboard = await session.scalar(stmt)
    if dashboard is None:
        raise AppException("dashboard_not_found", "This dashboard doesn't exist.", 404)
    mine = dashboard.owner_user_id == viewer.user_id
    if (need == "edit" and not mine) or (need == "delete" and not (mine or viewer.is_admin)):
        owner = (await names(session, dashboard.org_id, {dashboard.owner_user_id}))[
            dashboard.owner_user_id
        ]
        who = "its owner" if owner == FORMER_MEMBER else owner
        raise AppException(
            "read_only", f"Only {who} can change this dashboard. Make a copy to change it.", 403
        )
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


@dataclass(frozen=True)
class DataSource:
    """One data file of a dashboard and its key in the spec ("s1" is the first file)."""

    key: str
    dataset: Dataset


async def sources_of(
    session: AsyncSession, dashboard: Dashboard, first: Dataset
) -> list[DataSource]:
    rows = await session.execute(
        select(DashboardFile.source_key, Dataset)
        .join(Dataset, Dataset.id == DashboardFile.dataset_id)
        .where(
            DashboardFile.dashboard_id == dashboard.id,
            DashboardFile.org_id == dashboard.org_id,
            Dataset.org_id == dashboard.org_id,
        )
        .order_by(DashboardFile.source_key)
    )
    return [DataSource(FIRST_SOURCE, first)] + [DataSource(k, d) for k, d in rows.all()]


def profiles_of(sources: list[DataSource]) -> dict[str, dict[str, Any]]:
    return {s.key: s.dataset.profile for s in sources}


def paths_of(storage: Storage, sources: list[DataSource]) -> dict[str, Path]:
    return {s.key: parquet_path(storage, s.dataset) for s in sources}


# ---- Upload --------------------------------------------------------------------------------

MAX_ASK = 1000
BUILT_AS_ASKED = "I built the dashboard from your description. Ask here for any changes."
BUILT_WITHOUT_ASK = (
    "I couldn't follow your description this time, so this is the automatic dashboard. "
    "Ask here for the changes you want."
)


async def create_dataset(
    session: AsyncSession,
    viewer: Viewer,
    storage: Storage,
    data: bytes,
    file_name: str,
    sheet: str | None,
    first_spec: Any = None,
    ask: str | None = None,
    design: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read, profile and store an upload, then build its first dashboard.

    ``first_spec(profile, dataset_id, file_name)`` answers ``(spec, source, profile)`` (the
    profile with any columns the AI marked as codes); by default the rule-based dashboard.
    """
    dataset_id = uuid.uuid4()
    name, folder, read, profile = await read_upload(
        viewer, storage, dataset_id, data, file_name, sheet
    )
    try:
        before = new_usage(session)
        if first_spec is None:
            spec, source = rules.build(profile, str(dataset_id), name), "rules"
        else:
            spec, source, profile = await first_spec(profile, str(dataset_id), name)
        ai_rows = new_usage(session) - before  # before the flushes below save them
    except BaseException:
        storage.remove(folder)
        raise
    if design:
        # The layout and theme picked on the start page. One that doesn't fit is left out:
        # the dashboard still opens.
        parsed, problems = ops.parse_ops(design_ops(design))
        designed, more = ops.apply(spec, parsed, profile) if not problems else (None, problems)
        if designed is not None:
            spec = designed
        else:
            log.warning("upload: design left out (%s)", "; ".join((problems or more)[:3]))

    now = dt.datetime.now(dt.UTC)
    dataset = new_dataset(viewer, storage, dataset_id, name, folder, read, len(data), profile)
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
    if ask:
        # The description and what came of it start the chat, so the person sees both.
        reply = BUILT_AS_ASKED if source == "ai_create" else BUILT_WITHOUT_ASK
        session.add(ChatMessage(org_id=viewer.org_id, dashboard_id=dashboard.id,
                                user_id=viewer.user_id, role="person", text=ask))  # fmt: skip
        session.add(ChatMessage(org_id=viewer.org_id, dashboard_id=dashboard.id, user_id=None,
                                role="agent", text=reply, version_after=1))  # fmt: skip
    usage = spent(ai_rows, dashboard.id)
    await remember(session, viewer.org_id, {viewer.user_id: viewer.name})
    await session.flush()
    return {
        "dataset": dataset_view(dataset),
        "dashboard": await view(session, viewer, dashboard, dataset, spec_json),
        "usage": usage,
    }


def clean_name(file_name: str) -> str:
    return (file_name or "").strip().replace("\\", "/").rsplit("/", 1)[-1][:255] or "upload.csv"


async def read_upload(
    viewer: Viewer,
    storage: Storage,
    dataset_id: uuid.UUID,
    data: bytes,
    file_name: str,
    sheet: str | None,
) -> tuple[str, Path, Any, dict[str, Any]]:
    """Stores the upload, its clean Parquet copy and its profile (name, folder, read, profile).
    A file that can't be read leaves nothing behind."""
    name = clean_name(file_name)
    ext = ingest.extension_of(name)
    folder = storage.dataset_dir(viewer.org_id, dataset_id)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"source{ext}").write_bytes(data)
        read = await asyncio.to_thread(ingest.to_parquet, data, name, folder / PARQUET, sheet)
        profile = await asyncio.to_thread(profile_parquet, folder / PARQUET)
    except BaseException:
        storage.remove(folder)
        raise
    return name, folder, read, profile


def new_dataset(
    viewer: Viewer, storage: Storage, dataset_id: uuid.UUID, name: str, folder: Path, read: Any,
    size: int, profile: dict[str, Any],
) -> Dataset:  # fmt: skip
    return Dataset(
        id=dataset_id, org_id=viewer.org_id, owner_user_id=viewer.user_id, file_name=name,
        sheet=read.sheet, sheets=read.sheets, size_bytes=size, row_count=read.rows,
        profile=profile, storage_path=storage.relative(folder),
        expires_at=dt.datetime.now(dt.UTC) + KEEP_UPLOADS,
    )  # fmt: skip


# ---- More data files -----------------------------------------------------------------------

IDS_UNCHECKED = (
    "The AI couldn't check which whole-number fields of {file} are ids, so some charts may add "
    'them up. Use "Treat as an ID" in a field\'s menu for any that are.'
)


async def judge_ids(
    session: AsyncSession, viewer: Viewer, platform: Any, settings: Settings | None,
    profile: dict[str, Any], file_name: str,
) -> tuple[dict[str, Any], str | None]:  # fmt: skip
    """The profile with its whole-number columns judged by the AI as ids or amounts (docs/spec.md
    section 7, ``column_kinds``), so no chart adds up an id. Nothing to judge costs nothing.
    Without AI the profile stays as it was, with a note saying so."""
    if not ai.unjudged(profile):
        return profile, None
    answer = None
    if platform is not None and settings is not None and await ai.can_ask(platform, viewer):
        answer = await run_ai_step(
            session, viewer, platform, ai.kinds_step(profile),
            ai.kinds_text(profile, file_name), settings=settings,
        )  # fmt: skip
    if answer is None:
        return profile, IDS_UNCHECKED.format(file=file_name)
    return answer, None


def inherited_kinds(profile: dict[str, Any], parts: list[dict[str, Any]]) -> dict[str, Any]:
    """A linked or stacked file keeps what was already judged about its columns: a column of
    the same name and type that was an id (or an amount) in a file it came from still is."""
    codes, amounts = set(), set()
    for part in parts:
        for c in part["columns"]:
            if c.get("code"):
                codes.add((c["name"], c["type"]))
            elif c.get("amount"):
                amounts.add((c["name"], c["type"]))
    marked = [
        {**c, "role": "dimension", "code": True} if (c["name"], c["type"]) in codes
        else {**c, "amount": True} if (c["name"], c["type"]) in amounts else c
        for c in profile["columns"]
    ]  # fmt: skip
    return {**profile, "columns": marked}


TOO_MANY_FILES = f"A dashboard can use at most {MAX_SOURCES} data files."
FILE_IN_USE = (
    "Charts or filters still use this file. Remove them, or point them at another file, first."
)
FILE_IN_HISTORY = (
    "An earlier version of this dashboard uses this file, and History can bring it back, so the "
    "file stays."
)


async def add_file(
    session: AsyncSession,
    viewer: Viewer,
    storage: Storage,
    dashboard_id: uuid.UUID,
    data: bytes,
    file_name: str,
    sheet: str | None,
    base_version: int,
    platform: Any = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Adds a data file to a dashboard as its own data source (docs/spec.md section 4), with a
    few charts of it from the rules where there is room. Saves a new version (``source``
    ``click``), so undo takes the charts away; the file stays in the Data panel."""
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
    check_base(dashboard, base_version)
    sources = await sources_of(session, dashboard, dataset)
    key = next_source_key([s.key for s in sources])
    if key is None:
        raise AppException("too_many_files", TOO_MANY_FILES, 422)
    dataset_id = uuid.uuid4()
    name, folder, read, profile = await read_upload(
        viewer, storage, dataset_id, data, file_name, sheet
    )
    try:
        profile, note = await judge_ids(session, viewer, platform, settings, profile, name)
        added = new_dataset(viewer, storage, dataset_id, name, folder, read, len(data), profile)
        session.add(added)
        await session.flush()
        session.add(DashboardFile(org_id=viewer.org_id, dashboard_id=dashboard.id,
                                  dataset_id=dataset_id, source_key=key))  # fmt: skip
        await session.flush()
        sources.append(DataSource(key, added))
        current = await spec_of(session, dashboard)
        new = with_charts_of(current, profiles_of(sources), key, profile, name)
        await save_version(session, viewer, dashboard, new, "click")
    except BaseException:
        storage.remove(folder)
        raise
    shown = await view(session, viewer, dashboard, dataset, new)
    return {**shown, "notice": note} if note else shown


ADDED_CHARTS = 3


def with_charts_of(
    spec: Spec, profiles: dict[str, Any], key: str, profile: dict[str, Any], file_name: str
) -> Spec:
    """``spec`` with up to three of the rules' charts for the new file (fewer when the dashboard
    is nearly full; none when it is full or the rules find nothing worth charting)."""
    room = min(ADDED_CHARTS, MAX_CHARTS - len(spec.charts))
    if room <= 0:
        return spec
    suggested = rules.build(profile, spec.dataset_id, file_name)
    # Charts that compare or track come first; numbers on their own are less telling.
    picked = sorted(suggested.charts, key=lambda c: c.type == "kpi")[:room]
    operations = [
        ops.AddChart(op="add_chart",
                     chart=c.model_copy(update={"id": "", "position": None, "source": key}))
        for c in picked
    ]  # fmt: skip
    new, problems = ops.apply(spec, operations, profiles)
    if new is None:  # pragma: no cover: rules only name columns of the profile
        log.warning("charts for an added file were refused: %s", problems[:3])
        return spec
    return new


async def remove_file(
    session: AsyncSession,
    viewer: Viewer,
    storage: Storage,
    dashboard_id: uuid.UUID,
    key: str,
) -> dict[str, Any]:
    """Takes a data file off a dashboard when nothing in any version uses it. The first file
    stays: the dashboard was made from it."""
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
    link = await session.scalar(
        select(DashboardFile).where(
            DashboardFile.dashboard_id == dashboard.id,
            DashboardFile.org_id == viewer.org_id,
            DashboardFile.source_key == key,
        )
    )
    if link is None:
        if key == FIRST_SOURCE:
            raise AppException(
                "first_file", "The dashboard was made from this file, so it stays.", 422
            )
        raise AppException("file_not_found", "This dashboard has no such file.", 404)

    def uses(spec: Spec) -> bool:
        return (
            any(c.source == key for c in spec.charts)
            or any(f.source == key for f in spec.filters)
            or any(key in (r.main, r.other) for r in spec.relationships)
        )

    if uses(await spec_of(session, dashboard)):
        raise AppException("file_in_use", FILE_IN_USE, 409)
    rows = await session.scalars(
        select(DashboardVersion.spec).where(
            DashboardVersion.dashboard_id == dashboard.id,
            DashboardVersion.org_id == viewer.org_id,
        )
    )
    if any(uses(Spec.model_validate(raw)) for raw in rows):
        raise AppException("file_in_use", FILE_IN_HISTORY, 409)
    removed = await session.get(Dataset, link.dataset_id)
    await session.delete(link)
    await session.flush()
    if removed is not None:
        await drop_if_unused(session, storage, removed)
    spec = await spec_of(session, dashboard)
    return await view(session, viewer, dashboard, dataset, spec)


def ai_first_spec(
    session: AsyncSession,
    viewer: Viewer,
    platform: Any,
    settings: Settings,
    model: str | None,
    ask: str | None = None,
):
    """The first dashboard from the AI step (following ``ask``, the person's description, when
    there is one), or the rule-based one when the AI can't help."""

    async def first(profile: dict[str, Any], dataset_id: str, file_name: str):
        answer = await run_ai_step(
            session, viewer, platform, ai.create_step(profile, dataset_id, ask),
            ai.create_text(profile, file_name, ask), model=model, settings=settings,
        )  # fmt: skip
        if answer is not None:
            return answer.spec, "ai_create", answer.profile
        return rules.build(profile, dataset_id, file_name), "rules", profile

    return first


# ---- Reading -------------------------------------------------------------------------------


async def list_dashboards(
    session: AsyncSession, viewer: Viewer, platform: Any = None
) -> list[dict[str, Any]]:
    # The start page: keep the person's DataMondo name current, so colleagues see who owns
    # what even before the person changes anything.
    await remember(session, viewer.org_id, {viewer.user_id: viewer.name})
    has_shares = (
        select(DashboardShare.id).where(DashboardShare.dashboard_id == Dashboard.id).exists()
    )
    rows = (
        await session.execute(
            select(Dashboard, Dataset.file_name, has_shares, DashboardVersion.spec)
            .join(Dataset, Dataset.id == Dashboard.dataset_id)
            .join(
                DashboardVersion,
                (DashboardVersion.dashboard_id == Dashboard.id)
                & (DashboardVersion.org_id == Dashboard.org_id)
                & (DashboardVersion.version == Dashboard.current_version),
            )
            .where(visible(viewer))
            .order_by(Dashboard.updated_at.desc())
            .limit(200)
        )
    ).all()
    owner_ids = {d.owner_user_id for d, _, _, _ in rows}
    if platform is not None:
        await learn_names(session, platform, viewer, owner_ids)
    owners = await names(session, viewer.org_id, owner_ids)
    return [
        {
            "id": str(d.id),
            "title": d.title,
            "file_name": file_name,
            "updated_at": d.updated_at.isoformat(),
            "owner": {"user_id": str(d.owner_user_id), "name": owners[d.owner_user_id]},
            "mine": d.owner_user_id == viewer.user_id,
            "shared": bool(d.shared_with_org or shared),
            "layout": layout(spec),
        }
        for d, file_name, shared, spec in rows
    ]


def layout(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Where each chart sits, for the small sketch on the start page's cards: type and grid
    box only, never titles, fields or data."""
    out = []
    for chart in spec.get("charts", []):
        p = chart.get("position")
        if p:
            out.append({"type": chart["type"], **{k: p[k] for k in ("col", "row", "w", "h")}})
    return out


async def get_dashboard(
    session: AsyncSession, viewer: Viewer, dashboard_id: uuid.UUID
) -> dict[str, Any]:
    dashboard, dataset = await load(session, viewer, dashboard_id)
    spec = await spec_of(session, dashboard)
    return await view(session, viewer, dashboard, dataset, spec)


async def dashboard_data(
    session: AsyncSession, viewer: Viewer, storage: Storage, dashboard_id: uuid.UUID
) -> dict[str, Any]:
    dashboard, dataset = await load(session, viewer, dashboard_id)
    spec = await spec_of(session, dashboard)
    sources = await sources_of(session, dashboard, dataset)
    charts = await asyncio.to_thread(
        query.dashboard_data, spec, profiles_of(sources), paths_of(storage, sources)
    )
    return {"version": dashboard.current_version, "charts": charts}


FROM_NUMBERS = "The findings come straight from the numbers."
SUMMARY_UNAVAILABLE = "The AI isn't available right now. " + FROM_NUMBERS
SUMMARY_FAILED = "The AI couldn't write a summary this time. " + FROM_NUMBERS
SUMMARY_NOTHING = "There is nothing to summarize yet: add a chart that compares or tracks values."


async def dashboard_findings(
    session: AsyncSession, viewer: Viewer, storage: Storage, dashboard_id: uuid.UUID
) -> dict[str, Any]:
    """What stands out in each chart, from its own numbers (no AI)."""
    dashboard, dataset = await load(session, viewer, dashboard_id)
    spec = await spec_of(session, dashboard)
    sources = await sources_of(session, dashboard, dataset)
    data = await asyncio.to_thread(
        query.dashboard_data, spec, profiles_of(sources), paths_of(storage, sources)
    )
    return {"version": dashboard.current_version, "findings": findings.findings(spec, data)}


async def dashboard_summary(
    session: AsyncSession,
    viewer: Viewer,
    platform: Any,
    settings: Settings,
    storage: Storage,
    dashboard_id: uuid.UUID,
    model: str | None,
) -> dict[str, Any]:
    """The findings in two or three sentences by the AI, which may only repeat their numbers.
    Without AI, no summary and a plain reason; the findings stand on their own."""
    found = await dashboard_findings(session, viewer, storage, dashboard_id)
    facts = [f["text"] for f in found["findings"]]
    base = {"version": found["version"], "findings": found["findings"], "summary": None}
    if not facts:
        return {**base, "message": SUMMARY_NOTHING}
    dashboard, _ = await load(session, viewer, dashboard_id)
    if not await ai.can_ask(platform, viewer):
        return {**base, "message": SUMMARY_UNAVAILABLE}
    before = new_usage(session)
    summary = await run_ai_step(
        session, viewer, platform, ai.summary_step(facts),
        ai.summary_text(dashboard.title, facts), model=model, settings=settings,
    )  # fmt: skip
    usage = spent(new_usage(session) - before, dashboard.id)
    if summary is None:
        return {**base, "message": SUMMARY_FAILED, "usage": usage}
    return {**base, "summary": summary, "message": None, "usage": usage}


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
    await remember(session, viewer.org_id, {viewer.user_id: viewer.name})
    await session.flush()


def check_base(dashboard: Dashboard, base_version: int) -> None:
    if base_version != dashboard.current_version:
        raise AppException(
            "version_conflict",
            "This dashboard changed in another window. Reload to see the latest version.",
            409,
        )


async def with_calc_columns(
    storage: Storage, spec: Spec, parsed: list[Any], sources: list[DataSource]
) -> None:
    """Works out each new calculated field's values from its data file (``AddCalc.column``);
    whatever the request sent there is replaced. A formula that doesn't fit is left for
    ``ops.apply`` to explain."""
    work_out = calc_columns(storage, spec, sources)
    for op in parsed:
        if isinstance(op, ops.AddCalc):
            op.column = None
    await asyncio.to_thread(work_out, parsed)


def calc_columns(storage: Storage, spec: Spec, sources: list[DataSource]):
    """A function filling each ``AddCalc.column`` in a list of operations from its data file
    (a formula that doesn't fit is left for ``ops.apply`` to explain). Chat's AI step uses it
    to check a calculated field it adds, as the "new field" box does."""
    by_key = {s.key: s for s in sources}

    def work_out(parsed: list[Any]) -> None:
        params = fields.parameter_values(spec)
        params.update({op.parameter.name: (op.parameter.type, op.parameter.value)
                       for op in parsed if isinstance(op, ops.AddParameter)})  # fmt: skip
        for op in parsed:
            if not isinstance(op, ops.AddCalc):
                continue
            op.column = None
            source = by_key.get(op.source)
            if source is None:
                continue
            cols = {c["name"]: c for c in source.dataset.profile["columns"]}
            try:
                compiled = formula.compile_formula(op.formula, cols, params)
            except formula.FormulaError:
                continue
            name = " ".join(op.name.split())
            op.column = profile_calc(parquet_path(storage, source.dataset), name, compiled.sql)

    return work_out


async def apply_ops(
    session: AsyncSession,
    viewer: Viewer,
    dashboard_id: uuid.UUID,
    raw_ops: Any,
    base_version: int,
    storage: Storage | None = None,
) -> dict[str, Any]:
    """Click edits: operations from the screen, no AI."""
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
    check_base(dashboard, base_version)
    parsed, problems = ops.parse_ops(raw_ops)
    if not problems:
        current = await spec_of(session, dashboard)
        sources = await sources_of(session, dashboard, dataset)
        if storage is not None:
            await with_calc_columns(storage, current, parsed, sources)
        new, problems = ops.apply(current, parsed, profiles_of(sources))
    if problems:
        raise AppException(
            "invalid_edit", "That change doesn't fit this chart: " + "; ".join(problems[:3]), 422
        )
    assert new is not None
    await save_version(session, viewer, dashboard, new, "click")
    return await view(session, viewer, dashboard, dataset, new)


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
    storage: Storage | None = None,
) -> dict[str, Any]:
    """A chat edit (docs/spec.md section 7): the AI answers operations, code checks them; or
    a question about the data, answered from the charts' own values."""
    message = message.strip()
    if not 1 <= len(message) <= MAX_MESSAGE:
        raise AppException("message_length", f"Write between 1 and {MAX_MESSAGE} characters.", 422)
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
    check_base(dashboard, base_version)
    current = await spec_of(session, dashboard)
    if chart_id is not None and current.chart(chart_id) is None:
        chart_id = None
    earlier = (
        await session.scalars(
            select(ChatMessage)
            .where(ChatMessage.dashboard_id == dashboard.id, ChatMessage.org_id == viewer.org_id)
            .order_by(ChatMessage.id.desc())
            .limit(ai.RECENT_CHAT)
        )
    ).all()
    # A reply that says the change failed is marked, so "retry" redoes that request.
    recent = [
        {"from": m.role, "text": m.text[: ai.RECENT_TEXT]}
        | (
            {"failed": True}
            if m.role == "agent" and m.text in (CHAT_FAILED, CHAT_UNAVAILABLE)
            else {}
        )
        for m in reversed(earlier)
    ]
    session.add(ChatMessage(org_id=viewer.org_id, dashboard_id=dashboard.id,
                            user_id=viewer.user_id, role="person", text=message))  # fmt: skip
    can_ask = await ai.can_ask(platform, viewer)
    answer = None
    before = new_usage(session)
    if can_ask:
        sources = await sources_of(session, dashboard, dataset)
        files = {s.key: s.dataset.file_name for s in sources}
        values: dict[str, Any] = {}
        if storage is not None:
            try:
                data = await asyncio.to_thread(
                    query.dashboard_data, current, profiles_of(sources), paths_of(storage, sources)
                )
                values = ai.chart_values(current, data)
            except Exception:  # noqa: BLE001 - an answer without values beats no chat
                log.warning("chat: chart values unavailable", exc_info=True)
        answer = await run_ai_step(
            session, viewer, platform,
            ai.edit_step(current, profiles_of(sources), ai.answer_numbers(values),
                         calc_columns(storage, current, sources) if storage else None),
            ai.edit_text(current, fields.effective(current, profiles_of(sources)), message,
                         chart_id, files, values, recent),
            model=model, settings=settings,
        )  # fmt: skip
    ai_rows = new_usage(session) - before  # before save_version's flush saves them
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
    usage = spent(ai_rows, dashboard.id)
    await session.flush()
    return {
        "reply": reply,
        "usage": usage,
        "changed": changed,
        "dashboard": await view(session, viewer, dashboard, dataset, spec),
    }


async def chat_history(
    session: AsyncSession, viewer: Viewer, dashboard_id: uuid.UUID
) -> list[dict[str, Any]]:
    dashboard, _ = await load(session, viewer, dashboard_id, need="edit")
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
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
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
    return await view(session, viewer, dashboard, dataset, spec)


async def export(
    session: AsyncSession, viewer: Viewer, storage: Storage, dashboard_id: uuid.UUID
) -> tuple[Path, str]:
    """The ``.twbx`` of the current version (built once per version) and its download name."""
    dashboard, dataset = await load(session, viewer, dashboard_id)
    spec = await spec_of(session, dashboard)
    folder = storage.export_dir(viewer.org_id, dashboard.id)
    # One workbook per version and per writer: after a fix to the writer, a new download is
    # built with it, and the workbooks the old writer made are removed.
    target = folder / f"v{dashboard.current_version}-{build.WRITER_ID}.twbx"
    if not target.exists():
        for old in folder.glob("*.twbx") if folder.exists() else []:
            if not old.name.endswith(f"-{build.WRITER_ID}.twbx"):
                old.unlink(missing_ok=True)
        partial = target.with_name(f"{uuid.uuid4().hex}.partial")
        sources = await sources_of(session, dashboard, dataset)
        files = [
            build.DataFile(s.key, s.dataset.profile, parquet_path(storage, s.dataset),
                           s.dataset.file_name)
            for s in sources
        ]  # fmt: skip
        try:
            await asyncio.to_thread(build.build_twbx, spec, files, None, "", partial)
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
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="delete")
    sources = await sources_of(session, dashboard, dataset)
    await session.execute(delete(DashboardFile).where(DashboardFile.dashboard_id == dashboard.id))
    await session.execute(delete(ChatMessage).where(ChatMessage.dashboard_id == dashboard.id))
    await session.execute(delete(DashboardShare).where(DashboardShare.dashboard_id == dashboard.id))
    await session.execute(
        delete(DashboardVersion).where(DashboardVersion.dashboard_id == dashboard.id)
    )
    await session.delete(dashboard)
    await session.flush()
    storage.remove(storage.export_dir(viewer.org_id, dashboard.id))
    for s in sources:
        await drop_if_unused(session, storage, s.dataset)


async def drop_if_unused(session: AsyncSession, storage: Storage, dataset: Dataset) -> None:
    """Deletes a data file no dashboard uses any more."""
    first = await session.scalar(
        select(func.count()).select_from(Dashboard).where(Dashboard.dataset_id == dataset.id)
    )
    linked = await session.scalar(
        select(func.count())
        .select_from(DashboardFile)
        .where(DashboardFile.dataset_id == dataset.id)
    )
    if not first and not linked:
        await session.delete(dataset)
        await session.flush()
        storage.remove(storage.absolute(dataset.storage_path))


# ---- History -------------------------------------------------------------------------------


async def versions(
    session: AsyncSession, viewer: Viewer, dashboard_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Every version, newest first: who made it, when and how."""
    dashboard, _ = await load(session, viewer, dashboard_id)
    rows = list(
        await session.scalars(
            select(DashboardVersion)
            .where(
                DashboardVersion.dashboard_id == dashboard.id,
                DashboardVersion.org_id == viewer.org_id,
            )
            .order_by(DashboardVersion.version.desc())
        )
    )
    who = await names(session, viewer.org_id, {r.user_id for r in rows if r.user_id})
    return [
        {
            "version": r.version,
            "source": r.source,
            "by": {"user_id": str(r.user_id), "name": who[r.user_id]} if r.user_id else None,
            "created_at": r.created_at.isoformat(),
            "title": r.spec.get("title"),
            "charts": len(r.spec.get("charts", [])),
            "current": r.version == dashboard.current_version,
        }
        for r in rows
    ]


async def restore(
    session: AsyncSession, viewer: Viewer, dashboard_id: uuid.UUID, version: int, base_version: int
) -> dict[str, Any]:
    """An older version saved again as the newest, so nothing is lost."""
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
    check_base(dashboard, base_version)
    if not 1 <= version <= dashboard.latest_version:
        raise AppException("version_not_found", "That version doesn't exist.", 404)
    if version == dashboard.current_version:
        raise AppException("already_current", "That version is already the current one.", 409)
    spec = await spec_of(session, dashboard, version)
    await save_version(session, viewer, dashboard, spec, "restore")
    return await view(session, viewer, dashboard, dataset, spec)


# ---- Copy ----------------------------------------------------------------------------------

COPY_SUFFIX = " (copy)"


async def copy_dashboard(
    session: AsyncSession, viewer: Viewer, storage: Storage, dashboard_id: uuid.UUID
) -> dict[str, Any]:
    """The person's own dashboard from one they can see, on its own copy of the data file (so
    it stays when the original's owner deletes theirs)."""
    source, source_data = await load(session, viewer, dashboard_id)
    spec = await spec_of(session, source)
    dataset_id = uuid.uuid4()
    folder = storage.dataset_dir(viewer.org_id, dataset_id)
    folders = [folder]
    try:
        await asyncio.to_thread(
            storage.copy_folder, storage.absolute(source_data.storage_path), folder
        )
        title = spec.title[: MAX_TITLE - len(COPY_SUFFIX)] + COPY_SUFFIX
        copied = spec.model_copy(update={"title": title, "dataset_id": str(dataset_id)})
        now = dt.datetime.now(dt.UTC)
        dataset = Dataset(
            id=dataset_id, org_id=viewer.org_id, owner_user_id=viewer.user_id,
            file_name=source_data.file_name, sheet=source_data.sheet, sheets=source_data.sheets,
            size_bytes=source_data.size_bytes, row_count=source_data.row_count,
            profile=source_data.profile, storage_path=storage.relative(folder),
            expires_at=now + KEEP_UPLOADS,
        )  # fmt: skip
        dashboard = Dashboard(
            id=uuid.uuid4(), org_id=viewer.org_id, owner_user_id=viewer.user_id,
            dataset_id=dataset_id, title=title, current_version=1, latest_version=1,
            updated_at=now,
        )  # fmt: skip
        session.add(dataset)
        await session.flush()
        session.add(dashboard)
        await session.flush()
        session.add(
            DashboardVersion(
                org_id=viewer.org_id,
                dashboard_id=dashboard.id,
                version=1,
                spec=copied.model_dump(mode="json"),
                source="copy",
                user_id=viewer.user_id,
            )  # fmt: skip
        )
        for other in (await sources_of(session, source, source_data))[1:]:
            other_id = uuid.uuid4()
            other_folder = storage.dataset_dir(viewer.org_id, other_id)
            folders.append(other_folder)
            await asyncio.to_thread(
                storage.copy_folder, storage.absolute(other.dataset.storage_path), other_folder
            )
            d = other.dataset
            session.add(Dataset(
                id=other_id, org_id=viewer.org_id, owner_user_id=viewer.user_id,
                file_name=d.file_name, sheet=d.sheet, sheets=d.sheets, size_bytes=d.size_bytes,
                row_count=d.row_count, profile=d.profile,
                storage_path=storage.relative(other_folder), expires_at=now + KEEP_UPLOADS,
            ))  # fmt: skip
            await session.flush()
            session.add(DashboardFile(org_id=viewer.org_id, dashboard_id=dashboard.id,
                                      dataset_id=other_id, source_key=other.key))  # fmt: skip
        await remember(session, viewer.org_id, {viewer.user_id: viewer.name})
        await session.flush()
    except BaseException:
        for f in folders:
            storage.remove(f)
        raise
    return await view(session, viewer, dashboard, dataset, copied)


# ---- Sharing -------------------------------------------------------------------------------

MAX_SHARES = 50
DIRECTORY_CLOSED = (
    "Your organization hasn't opened its member list to members. Ask an admin to allow it in "
    "DataMondo, or share with the whole organization."
)


def directory_error(exc: GatewayError) -> AppException:
    if exc.code == "member_directory_restricted":
        return AppException(exc.code, DIRECTORY_CLOSED, 403)
    return AppException(exc.code, "DataMondo could not answer just now. Try again.", 502)


async def search_members(platform: Any, viewer: Viewer, search: str) -> list[dict[str, Any]]:
    """Colleagues for the share picker, from DataMondo's member directory. Emails are shown to
    tell people apart, never stored."""
    search = search.strip()
    if len(search) < 2:
        raise AppException("search_too_short", "Type at least 2 characters.", 422)
    try:
        found = await platform.list_members(viewer.agent_pass, search=search[:100])
    except GatewayError as exc:
        raise directory_error(exc) from None
    return [
        {"user_id": m.user_id, "name": m.display_name or m.email or "Member", "email": m.email}
        for m in found
        if m.user_id != str(viewer.user_id)
    ]


async def set_sharing(
    session: AsyncSession,
    viewer: Viewer,
    platform: Any,
    dashboard_id: uuid.UUID,
    org: bool,
    user_ids: list[str],
) -> dict[str, Any]:
    """Who the dashboard is shared with, replaced as a whole. People not already shared with
    must be active members of the organization, as DataMondo's directory says."""
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
    try:
        wanted = {uuid.UUID(u) for u in user_ids} - {viewer.user_id}
    except ValueError:
        raise AppException("not_a_member", "Pick people from the list.", 422) from None
    if len(wanted) > MAX_SHARES:
        raise AppException(
            "too_many_people", f"Share with at most {MAX_SHARES} people, or with everyone.", 422
        )
    current = set(
        await session.scalars(
            select(DashboardShare.user_id).where(DashboardShare.dashboard_id == dashboard.id)
        )
    )
    new = sorted(wanted - current, key=str)
    found: dict[uuid.UUID, str | None] = {}
    for start in range(0, len(new), 20):
        chunk = [str(u) for u in new[start : start + 20]]
        try:
            members = await platform.list_members(viewer.agent_pass, ids=chunk)
        except GatewayError as exc:
            raise directory_error(exc) from None
        found.update({uuid.UUID(m.user_id): m.display_name for m in members})
    if set(new) - set(found):
        raise AppException(
            "not_a_member", "Some of these people aren't members of your organization.", 422
        )
    await session.execute(
        delete(DashboardShare).where(
            DashboardShare.dashboard_id == dashboard.id,
            DashboardShare.user_id.not_in(wanted) if wanted else DashboardShare.id.is_not(None),
        )
    )
    for user_id in new:
        session.add(
            DashboardShare(org_id=viewer.org_id, dashboard_id=dashboard.id, user_id=user_id)
        )
    await remember(session, viewer.org_id, {**found, viewer.user_id: viewer.name})
    dashboard.shared_with_org = org
    await session.flush()
    spec = await spec_of(session, dashboard)
    return await view(session, viewer, dashboard, dataset, spec)


# ---- DataMondo items -----------------------------------------------------------------------


async def register(platform: Any, viewer: Viewer, dashboard: dict[str, Any]) -> None:
    """Tell DataMondo the dashboard's title, so Platform Admin shows AI usage per dashboard.
    The change is saved either way: a failure here is only logged."""
    item = {"item_id": dashboard["id"], "title": dashboard["title"], "kind": "dashboard"}
    try:
        await platform.register_items(viewer.agent_pass, [item])
    except GatewayError as exc:
        log.warning("register_items failed (%s)", exc.code)


# ---- Calculated fields from plain words (docs/spec.md section 7) --------------------------

CALC_UNAVAILABLE = (
    "The AI isn't available right now. Write the formula yourself, like [Sales] - [Cost]."
)
CALC_FAILED = "The AI couldn't write that formula. Try saying it another way, or write it yourself."


async def calc_from_words(
    session: AsyncSession,
    viewer: Viewer,
    platform: Any,
    settings: Settings,
    storage: Storage,
    dashboard_id: uuid.UUID,
    source: str,
    message: str,
    base_version: int,
    model: str | None,
) -> dict[str, Any]:
    """The AI writes a formula for what the person described; code checks it against the data
    file's columns, works out its values and adds it as a calculated field."""
    message = message.strip()
    if not 1 <= len(message) <= MAX_MESSAGE:
        raise AppException("message_length", f"Write between 1 and {MAX_MESSAGE} characters.", 422)
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
    check_base(dashboard, base_version)
    current = await spec_of(session, dashboard)
    sources = await sources_of(session, dashboard, dataset)
    by_key = {s.key: s for s in sources}
    if source not in by_key:
        raise AppException("file_not_found", "This dashboard has no such file.", 404)
    if not await ai.can_ask(platform, viewer):
        return {"dashboard": None, "message": CALC_UNAVAILABLE, "usage": None}
    cols = {c["name"]: c for c in by_key[source].dataset.profile["columns"]}
    calc_names = {c.name for c in current.calcs if c.source == source}
    before = new_usage(session)
    answer = await run_ai_step(
        session, viewer, platform,
        ai.formula_step(cols, calc_names, fields.parameter_values(current)),
        ai.formula_text(cols, message, current.parameters), model=model, settings=settings,
    )  # fmt: skip
    ai_rows = new_usage(session) - before
    if answer is None:
        await session.flush()
        return {"dashboard": None, "message": CALC_FAILED, "usage": spent(ai_rows, dashboard.id)}
    op = ops.AddCalc(op="add_calc", source=source, name=answer.name, formula=answer.formula)
    await with_calc_columns(storage, current, [op], sources)
    new, problems = ops.apply(current, [op], profiles_of(sources))
    if new is None:  # pragma: no cover: the AI step checked the formula
        raise AppException(
            "invalid_edit", "That field doesn't fit: " + "; ".join(problems[:3]), 422
        )
    await save_version(session, viewer, dashboard, new, "chat")
    return {
        "dashboard": await view(session, viewer, dashboard, dataset, new),
        "name": answer.name,
        "formula": answer.formula,
        "message": None,
        "usage": spent(ai_rows, dashboard.id),
    }


# ---- Explain a chart (docs/spec.md section 7) ---------------------------------------------

EXPLAIN_UNAVAILABLE = "The AI isn't available right now, so it can't explain this chart."
EXPLAIN_FAILED = "The AI couldn't explain this chart this time. Try again."
EXPLAIN_NOTHING = "This chart has no values to explain yet."


async def explain_chart(
    session: AsyncSession,
    viewer: Viewer,
    platform: Any,
    settings: Settings,
    storage: Storage,
    dashboard_id: uuid.UUID,
    chart_id: str,
    model: str | None,
) -> dict[str, Any]:
    """What a chart shows in plain words, and the points that stand out. The AI decides what is
    unusual; code checks each point is in the chart and each number is one of its own."""
    dashboard, dataset = await load(session, viewer, dashboard_id)
    spec = await spec_of(session, dashboard)
    chart = spec.chart(chart_id)
    if chart is None:
        raise AppException("chart_not_found", "This chart isn't on the dashboard anymore.", 404)
    sources = await sources_of(session, dashboard, dataset)
    data = await asyncio.to_thread(
        query.dashboard_data, spec.model_copy(update={"charts": [chart]}),
        profiles_of(sources), paths_of(storage, sources),
    )  # fmt: skip
    rows = data[chart.id]["rows"]
    base = {"version": dashboard.current_version, "chart_id": chart.id, "summary": None,
            "unusual": [], "usage": None}  # fmt: skip
    if not rows or chart.type == "table":
        return {**base, "message": EXPLAIN_NOTHING}
    if not await ai.can_ask(platform, viewer):
        return {**base, "message": EXPLAIN_UNAVAILABLE}
    before = new_usage(session)
    answer = await run_ai_step(
        session, viewer, platform, ai.explain_step(chart, rows), ai.explain_text(chart, rows),
        model=model, settings=settings,
    )  # fmt: skip
    usage = spent(new_usage(session) - before, dashboard.id)
    await session.flush()
    if answer is None:
        return {**base, "message": EXPLAIN_FAILED, "usage": usage}
    return {**base, "summary": answer.summary, "unusual": answer.unusual, "message": None,
            "usage": usage}  # fmt: skip


# ---- Rows of a data file (docs/spec.md section 4.4) -----------------------------------------

MAX_PAGE = 200


async def source_rows(
    session: AsyncSession,
    viewer: Viewer,
    storage: Storage,
    dashboard_id: uuid.UUID,
    key: str,
    search: str,
    offset: int,
    limit: int,
) -> dict[str, Any]:
    """A page of a data file's rows, calculated fields included; ``search`` keeps the rows with
    that text in any field."""
    dashboard, dataset = await load(session, viewer, dashboard_id)
    spec = await spec_of(session, dashboard)
    sources = {s.key: s for s in await sources_of(session, dashboard, dataset)}
    if key not in sources:
        raise AppException("file_not_found", "This dashboard has no such file.", 404)
    profile = fields.effective(spec, {key: sources[key].dataset.profile})[key]
    path = parquet_path(storage, sources[key].dataset)
    limit = max(1, min(limit, MAX_PAGE))
    offset = max(0, offset)
    search = search.strip()[:200]

    def read() -> dict[str, Any]:
        import duckdb

        con = duckdb.connect()
        try:
            source = query.source_sql(path, profile)
            names = [c["name"] for c in profile["columns"]]
            where, params = "", []
            if search:
                tests = [f"CAST({ingest.quote(n)} AS VARCHAR) ILIKE ?" for n in names]
                where = " WHERE " + " OR ".join(tests)
                params = [f"%{search}%"] * len(names)
            total = con.execute(f"SELECT count(*) FROM {source}{where}", params).fetchone()[0]
            result = con.execute(
                f"SELECT {', '.join(ingest.quote(n) for n in names)} FROM {source}{where} "
                f"LIMIT {limit} OFFSET {offset}",
                params,
            ).fetchall()
            return {"columns": names, "rows": [[plain(v) for v in r] for r in result],
                    "total": total}  # fmt: skip
        finally:
            con.close()

    return {"key": key, "offset": offset, **await asyncio.to_thread(read)}


# ---- Linking and stacking files (docs/spec.md section 4.3) ----------------------------------


async def _combined_source(
    session: AsyncSession,
    viewer: Viewer,
    storage: Storage,
    dashboard: Dashboard,
    dataset: Dataset,
    sources: list[DataSource],
    name: str,
    write: Any,
    parts: list[dict[str, Any]] | None = None,
    platform: Any = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Writes a combined file with ``write(target) -> rows`` and adds it as a data source. Its
    columns keep what was judged in ``parts`` (the files' profiles); the AI judges the rest."""
    key = next_source_key([s.key for s in sources])
    if key is None:
        raise AppException("too_many_files", TOO_MANY_FILES, 422)
    dataset_id = uuid.uuid4()
    folder = storage.dataset_dir(viewer.org_id, dataset_id)
    try:
        rows = await asyncio.to_thread(write, folder / PARQUET)
        profile = await asyncio.to_thread(profile_parquet, folder / PARQUET)
        profile = inherited_kinds(profile, parts or [])
        profile, note = await judge_ids(session, viewer, platform, settings, profile, name)
        read = ingest.Ingested(rows=rows, columns=[c["name"] for c in profile["columns"]])
        size = (folder / PARQUET).stat().st_size
        combined = new_dataset(viewer, storage, dataset_id, name[:255], folder, read, size, profile)
        session.add(combined)
        await session.flush()
        session.add(DashboardFile(org_id=viewer.org_id, dashboard_id=dashboard.id,
                                  dataset_id=dataset_id, source_key=key))  # fmt: skip
        dashboard.updated_at = dt.datetime.now(dt.UTC)
        await session.flush()
    except BaseException:
        storage.remove(folder)
        raise
    spec = await spec_of(session, dashboard)
    shown = await view(session, viewer, dashboard, dataset, spec)
    return {"key": key, "dashboard": shown, **({"notice": note} if note else {})}


async def link_files(
    session: AsyncSession,
    viewer: Viewer,
    storage: Storage,
    dashboard_id: uuid.UUID,
    main_key: str,
    other_key: str,
    keys: list[tuple[str, str]],
    platform: Any = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
    sources = await sources_of(session, dashboard, dataset)
    by_key = {s.key: s for s in sources}
    if main_key not in by_key or other_key not in by_key:
        raise AppException("file_not_found", "This dashboard has no such file.", 404)
    if main_key == other_key:
        raise AppException("link_same", "Pick two different files to link.", 422)
    main, other = by_key[main_key].dataset, by_key[other_key].dataset
    left = combine.Side(parquet_path(storage, main), main.profile, main.file_name)
    right = combine.Side(parquet_path(storage, other), other.profile, other.file_name)
    name = f"{main.file_name} + {other.file_name}"
    return await _combined_source(
        session, viewer, storage, dashboard, dataset, sources, name,
        lambda target: combine.link(left, right, keys, target),
        [main.profile, other.profile], platform, settings,
    )  # fmt: skip


async def stack_files(
    session: AsyncSession,
    viewer: Viewer,
    storage: Storage,
    dashboard_id: uuid.UUID,
    keys: list[str],
    platform: Any = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
    sources = await sources_of(session, dashboard, dataset)
    by_key = {s.key: s for s in sources}
    keys = list(dict.fromkeys(keys))
    if any(k not in by_key for k in keys):
        raise AppException("file_not_found", "This dashboard has no such file.", 404)
    sides = [
        combine.Side(parquet_path(storage, by_key[k].dataset), by_key[k].dataset.profile,
                     by_key[k].dataset.file_name)
        for k in keys
    ]  # fmt: skip
    name = " + ".join(by_key[k].dataset.file_name for k in keys)
    return await _combined_source(
        session, viewer, storage, dashboard, dataset, sources, name,
        lambda target: combine.stack(sides, target),
        [s.profile for s in sides], platform, settings,
    )  # fmt: skip


# ---- Design templates (docs/spec.md section 5.6) -------------------------------------------

MAX_TEMPLATES = 50


def template_view(template: DesignTemplate, viewer: Viewer) -> dict[str, Any]:
    return {
        "id": str(template.id),
        "name": template.name,
        "boxes": template.boxes,
        "theme": template.theme,
        "mine": template.created_by == viewer.user_id,
        "can_delete": template.created_by == viewer.user_id or viewer.is_admin,
    }


async def list_templates(session: AsyncSession, viewer: Viewer) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(DesignTemplate)
        .where(DesignTemplate.org_id == viewer.org_id)
        .order_by(DesignTemplate.created_at.desc())
        .limit(MAX_TEMPLATES)
    )
    # The ready-made designs first, then the organization's own.
    return designs.views() + [template_view(t, viewer) for t in rows]


async def save_template(
    session: AsyncSession, viewer: Viewer, dashboard_id: uuid.UUID, name: str
) -> dict[str, Any]:
    """The dashboard's layout and theme, saved for everyone in the organization to reuse."""
    name = " ".join(name.split())
    if not 1 <= len(name) <= 80:
        raise AppException("template_name", "Give the design a name of 1 to 80 characters.", 422)
    dashboard, _ = await load(session, viewer, dashboard_id)
    count = await session.scalar(
        select(func.count()).select_from(DesignTemplate).where(
            DesignTemplate.org_id == viewer.org_id
        )
    )  # fmt: skip
    if (count or 0) >= MAX_TEMPLATES:
        raise AppException(
            "too_many_templates",
            f"Your organization has {MAX_TEMPLATES} saved designs. Delete one to save another.",
            422,
        )
    spec = await spec_of(session, dashboard)
    template = DesignTemplate(
        org_id=viewer.org_id,
        created_by=viewer.user_id,
        name=name,
        boxes=[b.model_dump() for b in layouts.boxes_of(spec.charts)],
        theme=spec.theme.model_dump(),
    )
    session.add(template)
    await session.flush()
    return template_view(template, viewer)


async def delete_template(session: AsyncSession, viewer: Viewer, template_id: uuid.UUID) -> None:
    template = await session.scalar(
        select(DesignTemplate).where(
            DesignTemplate.id == template_id, DesignTemplate.org_id == viewer.org_id
        )
    )
    if template is None:
        raise AppException("template_not_found", "This design isn't saved anymore.", 404)
    if template.created_by != viewer.user_id and not viewer.is_admin:
        raise AppException("forbidden", "Only who saved a design, or an admin, can delete it.", 403)
    await session.delete(template)
    await session.flush()


def design_ops(design: dict[str, Any]) -> list[dict[str, Any]]:
    """The operations for a design picked on the start page: a built-in layout or a saved
    one's boxes, and a theme."""
    out: list[dict[str, Any]] = []
    if design.get("layout"):
        out.append({"op": "set_layout", "layout": design["layout"]})
    elif design.get("boxes"):
        out.append({"op": "set_layout", "boxes": design["boxes"]})
    if design.get("theme"):
        out.append({"op": "set_theme", "theme": design["theme"]})
    return out
