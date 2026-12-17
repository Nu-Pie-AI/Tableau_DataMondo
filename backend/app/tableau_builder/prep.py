"""Data prep: cleaning a dashboard's file and checking how two files relate (docs/spec.md
sections 4.5 and 4.6).

Cleaning never changes a file. It writes a cleaned copy as a new data source and, in the same
step, moves the dashboard onto it in a new version, so undo and History go back to the old
file, and other dashboards (copies have their own files) never see the change.
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Viewer
from app.core.exceptions import AppException
from app.tableau_builder import clean, combine, formula, ingest, ops
from app.tableau_builder.ai import with_codes
from app.tableau_builder.models import DashboardFile
from app.tableau_builder.profile import profile_calc, profile_parquet
from app.tableau_builder.service import (
    PARQUET,
    TOO_MANY_FILES,
    DataSource,
    check_base,
    load,
    new_dataset,
    parquet_path,
    profiles_of,
    save_version,
    sources_of,
    spec_of,
    view,
)
from app.tableau_builder.spec import Spec, next_source_key
from app.tableau_builder.storage import Storage

CLEANED = " (cleaned)"
NOTHING_TO_CLEAN = "None of these fixes would change the file."


def _source(sources: list[DataSource], key: str) -> DataSource:
    found = next((s for s in sources if s.key == key), None)
    if found is None:
        raise AppException("file_not_found", "This dashboard has no such file.", 404)
    return found


async def clean_suggestions(
    session: AsyncSession, viewer: Viewer, storage: Storage, dashboard_id: uuid.UUID, key: str
) -> dict[str, Any]:
    dashboard, dataset = await load(session, viewer, dashboard_id)
    source = _source(await sources_of(session, dashboard, dataset), key)
    found = await asyncio.to_thread(
        clean.suggestions, parquet_path(storage, source.dataset), source.dataset.profile
    )
    return {"key": key, "suggestions": found}


def cleaned_name(file_name: str) -> str:
    if CLEANED in file_name:
        return file_name
    path = Path(file_name)
    return f"{path.stem}{CLEANED}{path.suffix}"[:255]


def moved_to(spec: Spec, old: str, new: str) -> Spec:
    """The spec with everything that used source ``old`` using ``new`` instead."""
    moved = spec.model_copy(deep=True)
    for item in [*moved.charts, *moved.filters, *moved.fields, *moved.calcs]:
        if item.source == old:
            item.source = new
    for r in moved.relationships:
        r.main = new if r.main == old else r.main
        r.other = new if r.other == old else r.other
    return moved


def _recalc(spec: Spec, key: str, path: Path, profile: dict[str, Any]) -> list[str]:
    """Works the moved calculated fields out again over the cleaned file."""
    cols = {c["name"]: c for c in profile["columns"]}
    problems: list[str] = []
    for calc in spec.calcs:
        if calc.source != key:
            continue
        try:
            compiled = formula.compile_formula(calc.formula, cols)
        except formula.FormulaError as exc:
            problems.append(f"{calc.name}: {exc}")
            continue
        calc.column = profile_calc(path, calc.name, compiled.sql)
    return problems


async def clean_file(
    session: AsyncSession,
    viewer: Viewer,
    storage: Storage,
    dashboard_id: uuid.UUID,
    key: str,
    actions: list[dict[str, Any]],
    base_version: int,
) -> dict[str, Any]:
    dashboard, dataset = await load(session, viewer, dashboard_id, lock=True, need="edit")
    check_base(dashboard, base_version)
    sources = await sources_of(session, dashboard, dataset)
    old = _source(sources, key)
    new_key = next_source_key([s.key for s in sources])
    if new_key is None:
        raise AppException("too_many_files", TOO_MANY_FILES, 422)
    dataset_id = uuid.uuid4()
    folder = storage.dataset_dir(viewer.org_id, dataset_id)
    target = folder / PARQUET
    try:
        rows, changes, changed = await asyncio.to_thread(
            clean.apply, parquet_path(storage, old.dataset), old.dataset.profile, actions, target
        )
        if not changed:
            raise AppException("nothing_to_clean", NOTHING_TO_CLEAN, 422)
        profile = await asyncio.to_thread(profile_parquet, target)
        kept = {c["name"]: c["type"] for c in profile["columns"]}
        codes = [
            c["name"]
            for c in old.dataset.profile["columns"]
            if c.get("code") and kept.get(c["name"]) == c["type"]
        ]
        profile = with_codes(profile, codes) if codes else profile
        read = ingest.Ingested(rows=rows, columns=list(kept))
        read.sheet, read.sheets = old.dataset.sheet, old.dataset.sheets
        name = cleaned_name(old.dataset.file_name)
        added = new_dataset(
            viewer, storage, dataset_id, name, folder, read, target.stat().st_size, profile
        )
        current = await spec_of(session, dashboard)
        spec = moved_to(current, key, new_key)
        problems = await asyncio.to_thread(_recalc, spec, new_key, target, profile)
        profiles = {**profiles_of(sources), new_key: profile}
        try:
            spec = Spec.model_validate(spec.model_dump())
        except ValueError as exc:  # pragma: no cover: moving keys keeps the shape
            problems.append(str(exc))
        problems += ops.check_spec(spec, profiles)
        if problems:
            raise AppException(
                "invalid_edit",
                "After cleaning, some of the dashboard wouldn't work: " + "; ".join(problems[:3]),
                422,
            )
        session.add(added)
        await session.flush()
        session.add(DashboardFile(org_id=viewer.org_id, dashboard_id=dashboard.id,
                                  dataset_id=dataset_id, source_key=new_key))  # fmt: skip
        await session.flush()
        await save_version(session, viewer, dashboard, spec, "click")
    except BaseException:
        storage.remove(folder)
        raise
    return {
        "key": new_key,
        "changes": changes,
        "dashboard": await view(session, viewer, dashboard, dataset, spec),
    }


async def check_relationship(
    session: AsyncSession,
    viewer: Viewer,
    storage: Storage,
    dashboard_id: uuid.UUID,
    main_key: str,
    other_key: str,
    keys: list[tuple[str, str]],
) -> dict[str, Any]:
    dashboard, dataset = await load(session, viewer, dashboard_id)
    sources = await sources_of(session, dashboard, dataset)
    main, other = _source(sources, main_key).dataset, _source(sources, other_key).dataset
    if main_key == other_key:
        raise AppException("link_same", "Pick two different files to relate.", 422)
    left = combine.Side(parquet_path(storage, main), main.profile, main.file_name)
    right = combine.Side(parquet_path(storage, other), other.profile, other.file_name)
    return await asyncio.to_thread(combine.match, left, right, keys)
