"""HTTP routes (docs/spec.md section 4). DataMondo forwards
``/api/v1/agents/tableau-builder/<path>`` here as ``/<path>``. Every route depends on
``get_viewer``, so a request without a valid DataMondo pass never reaches the code below."""

from __future__ import annotations

import json
import uuid
import zlib
from collections.abc import AsyncIterator
from typing import Any

from datamondo_agent_kit import GatewayError
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Viewer, get_viewer
from app.core.exceptions import AppException
from app.tableau_builder import pieces, prep, service

router = APIRouter()

CHUNK = 1024 * 1024


async def db(request: Request) -> AsyncIterator[AsyncSession]:
    """One transaction per request: committed when the route returns, rolled back on error."""
    async with request.app.state.session_factory() as session, session.begin():
        yield session


class ChatBody(BaseModel):
    message: str = Field(max_length=4000)
    chart_id: str | None = Field(default=None, max_length=10)
    base_version: int = Field(ge=1)
    model: str | None = Field(default=None, max_length=120)


class SharingBody(BaseModel):
    org: bool
    user_ids: list[str] = Field(max_length=200)


class RestoreBody(BaseModel):
    version: int = Field(ge=1)
    base_version: int = Field(ge=1)


class TemplateBody(BaseModel):
    name: str = Field(max_length=200)
    dashboard_id: uuid.UUID


class OpsBody(BaseModel):
    ops: list[dict[str, Any]] = Field(max_length=20)
    base_version: int = Field(ge=1)


@router.get("/me")
async def me(viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    return {
        "person": {"user_id": str(viewer.user_id), "display_name": viewer.name},
        "access": {"is_admin": viewer.is_admin},
    }


@router.get("/models")
async def models(request: Request, viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    try:
        items = await request.app.state.platform.list_models(viewer.agent_pass)
    except GatewayError as exc:
        raise AppException(
            exc.code, "DataMondo could not answer just now. Try again.", 502
        ) from None
    return {"models": [{"id": m.id} for m in items]}


TOO_LARGE = "The file is larger than {mb} MB."


def gunzip(data: bytes, limit: int) -> bytes:
    """A file the screen compressed to fit through DataMondo, unpacked: never more than
    ``limit`` bytes, whatever the compressed size claims."""
    unpack = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = unpack.decompress(data, limit + 1)
    except zlib.error:
        raise AppException(
            "file_unreadable",
            "We couldn't read this file. Save it as CSV or .xlsx and try again.",
            422,
        ) from None
    if len(out) > limit or unpack.unconsumed_tail:
        raise AppException("file_too_large", TOO_LARGE.format(mb=limit // (1024 * 1024)), 413)
    if not unpack.eof:
        raise AppException(
            "file_unreadable",
            "We couldn't read this file. Save it as CSV or .xlsx and try again.",
            422,
        )
    return out


async def read_upload(file: UploadFile, limit: int, encoding: str | None = None) -> bytes:
    parts: list[bytes] = []
    size = 0
    while chunk := await file.read(CHUNK):
        size += len(chunk)
        if size > limit:
            raise AppException("file_too_large", TOO_LARGE.format(mb=limit // (1024 * 1024)), 413)
        parts.append(chunk)
    data = b"".join(parts)
    if encoding == "gzip":
        return gunzip(data, limit)
    if encoding:
        raise AppException("encoding", "Files come plain or compressed with gzip.", 422)
    return data


async def received(
    state: Any,
    viewer: Viewer,
    file: UploadFile | None,
    upload_id: uuid.UUID | None,
    file_name: str | None,
    encoding: str | None,
) -> tuple[bytes, str]:
    """The uploaded file and its name: sent whole (``file``), or in pieces (``upload_id`` and
    ``file_name``). Compressed text files are unpacked."""
    limit = state.settings.max_upload_bytes
    if file is not None:
        name = file.filename or ""
        service.ingest.extension_of(name)  # refuse other types before reading
        return await read_upload(file, limit, encoding), name
    if upload_id is None or not file_name:
        raise AppException("no_file", "Send a file.", 422)
    service.ingest.extension_of(file_name)
    data = pieces.take(state.storage, viewer, upload_id)
    if encoding == "gzip":
        return gunzip(data, limit), file_name
    if encoding:
        raise AppException("encoding", "Files come plain or compressed with gzip.", 422)
    if len(data) > limit:
        raise AppException("file_too_large", TOO_LARGE.format(mb=limit // (1024 * 1024)), 413)
    return data, file_name


@router.post("/uploads", status_code=201)
async def start_upload(request: Request, viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    """Starts an upload sent in pieces (a file larger than DataMondo passes in one request)."""
    return {"upload_id": str(pieces.start(request.app.state.storage, viewer))}


@router.post("/uploads/{upload_id}/pieces")
async def add_piece(
    upload_id: uuid.UUID,
    request: Request,
    index: int = Form(...),
    piece: UploadFile = File(...),
    viewer: Viewer = Depends(get_viewer),
) -> dict[str, Any]:
    data = await piece.read(pieces.MAX_PIECE + 1)
    state = request.app.state
    held = pieces.add(
        state.storage, viewer, upload_id, index, data, state.settings.max_upload_bytes
    )
    return {"bytes": held}


@router.post("/datasets", status_code=201)
async def upload(
    request: Request,
    file: UploadFile | None = File(default=None),
    upload_id: uuid.UUID | None = Form(default=None),
    file_name: str | None = Form(default=None, max_length=255),
    sheet: str | None = Form(default=None, max_length=255),
    model: str | None = Form(default=None, max_length=120),
    encoding: str | None = Form(default=None, max_length=10),
    ask: str | None = Form(default=None, max_length=service.MAX_ASK),
    design: str | None = Form(default=None, max_length=20_000),
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    state = request.app.state
    try:
        picked = json.loads(design) if design else None
    except ValueError:
        raise AppException("design", "The design couldn't be read. Pick it again.", 422) from None
    if picked is not None and not isinstance(picked, dict):
        raise AppException("design", "The design couldn't be read. Pick it again.", 422)
    data, name = await received(state, viewer, file, upload_id, file_name, encoding)
    ask = (ask or "").strip() or None
    first = service.ai_first_spec(session, viewer, state.platform, state.settings, model, ask)
    created = await service.create_dataset(
        session, viewer, state.storage, data, name, sheet or None, first, ask, picked
    )
    await service.register(state.platform, viewer, created["dashboard"])
    return created


@router.get("/dashboards")
async def dashboards(
    request: Request, viewer: Viewer = Depends(get_viewer), session: AsyncSession = Depends(db)
) -> dict[str, Any]:
    platform = request.app.state.platform
    return {"dashboards": await service.list_dashboards(session, viewer, platform)}


@router.get("/dashboards/{dashboard_id}")
async def dashboard(
    dashboard_id: uuid.UUID,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return {"dashboard": await service.get_dashboard(session, viewer, dashboard_id)}


@router.get("/dashboards/{dashboard_id}/data")
async def dashboard_data(
    dashboard_id: uuid.UUID,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return await service.dashboard_data(session, viewer, request.app.state.storage, dashboard_id)


class SummaryBody(BaseModel):
    model: str | None = Field(default=None, max_length=120)


@router.get("/dashboards/{dashboard_id}/findings")
async def dashboard_findings(
    dashboard_id: uuid.UUID,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    storage = request.app.state.storage
    return await service.dashboard_findings(session, viewer, storage, dashboard_id)


@router.get("/dashboards/{dashboard_id}/usage")
async def dashboard_usage(
    dashboard_id: uuid.UUID,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return await service.dashboard_usage(session, viewer, dashboard_id)


@router.post("/dashboards/{dashboard_id}/summary")
async def dashboard_summary(
    dashboard_id: uuid.UUID,
    body: SummaryBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    state = request.app.state
    return await service.dashboard_summary(
        session, viewer, state.platform, state.settings, state.storage, dashboard_id, body.model
    )


@router.post("/dashboards/{dashboard_id}/ops")
async def edit(
    dashboard_id: uuid.UUID,
    body: OpsBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    changed = await service.apply_ops(
        session, viewer, dashboard_id, body.ops, body.base_version, request.app.state.storage
    )
    await service.register(request.app.state.platform, viewer, changed)
    return {"dashboard": changed}


@router.post("/dashboards/{dashboard_id}/chat")
async def chat(
    dashboard_id: uuid.UUID,
    body: ChatBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    state = request.app.state
    answer = await service.chat(
        session, viewer, state.platform, state.settings, dashboard_id, body.message,
        body.chart_id, body.base_version, body.model, state.storage,
    )  # fmt: skip
    if answer["changed"]:
        await service.register(state.platform, viewer, answer["dashboard"])
    return answer


@router.get("/dashboards/{dashboard_id}/chat")
async def chat_history(
    dashboard_id: uuid.UUID,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return {"messages": await service.chat_history(session, viewer, dashboard_id)}


@router.post("/dashboards/{dashboard_id}/undo")
async def undo(
    dashboard_id: uuid.UUID,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    moved = await service.move_version(session, viewer, dashboard_id, -1)
    await service.register(request.app.state.platform, viewer, moved)
    return {"dashboard": moved}


@router.post("/dashboards/{dashboard_id}/redo")
async def redo(
    dashboard_id: uuid.UUID,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    moved = await service.move_version(session, viewer, dashboard_id, 1)
    await service.register(request.app.state.platform, viewer, moved)
    return {"dashboard": moved}


@router.get("/dashboards/{dashboard_id}/versions")
async def versions(
    dashboard_id: uuid.UUID,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return {"versions": await service.versions(session, viewer, dashboard_id)}


@router.post("/dashboards/{dashboard_id}/restore")
async def restore(
    dashboard_id: uuid.UUID,
    body: RestoreBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    restored = await service.restore(session, viewer, dashboard_id, body.version, body.base_version)
    await service.register(request.app.state.platform, viewer, restored)
    return {"dashboard": restored}


@router.post("/dashboards/{dashboard_id}/copy", status_code=201)
async def copy(
    dashboard_id: uuid.UUID,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    state = request.app.state
    copied = await service.copy_dashboard(session, viewer, state.storage, dashboard_id)
    await service.register(state.platform, viewer, copied)
    return {"dashboard": copied}


@router.get("/members")
async def members(
    request: Request,
    search: str = Query(default="", max_length=100),
    viewer: Viewer = Depends(get_viewer),
) -> dict[str, Any]:
    return {"members": await service.search_members(request.app.state.platform, viewer, search)}


@router.put("/dashboards/{dashboard_id}/sharing")
async def sharing(
    dashboard_id: uuid.UUID,
    body: SharingBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return {
        "dashboard": await service.set_sharing(
            session, viewer, request.app.state.platform, dashboard_id, body.org, body.user_ids
        )
    }


TWBX_TYPE = "application/vnd.tableau.packaged-workbook"


@router.post("/dashboards/{dashboard_id}/export")
async def export(
    dashboard_id: uuid.UUID,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> FileResponse:
    path, name = await service.export(session, viewer, request.app.state.storage, dashboard_id)
    return FileResponse(path, media_type=TWBX_TYPE, filename=name)


@router.delete("/dashboards/{dashboard_id}", status_code=204)
async def delete_dashboard(
    dashboard_id: uuid.UUID,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> Response:
    await service.delete_dashboard(session, viewer, request.app.state.storage, dashboard_id)
    return Response(status_code=204)


@router.post("/dashboards/{dashboard_id}/files")
async def add_file(
    dashboard_id: uuid.UUID,
    request: Request,
    base_version: int = Form(...),
    file: UploadFile | None = File(default=None),
    upload_id: uuid.UUID | None = Form(default=None),
    file_name: str | None = Form(default=None, max_length=255),
    sheet: str | None = Form(default=None, max_length=255),
    encoding: str | None = Form(default=None, max_length=10),
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    """Another data file for the dashboard, as its own data source (docs/spec.md section 4)."""
    state = request.app.state
    data, name = await received(state, viewer, file, upload_id, file_name, encoding)
    updated = await service.add_file(
        session, viewer, state.storage, dashboard_id, data, name, sheet or None, base_version,
        state.platform, state.settings,
    )  # fmt: skip
    notice = updated.pop("notice", None)
    await service.register(state.platform, viewer, updated)
    return {"dashboard": updated, **({"notice": notice} if notice else {})}


@router.delete("/dashboards/{dashboard_id}/files/{key}")
async def remove_file(
    dashboard_id: uuid.UUID,
    key: str,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    removed = await service.remove_file(
        session, viewer, request.app.state.storage, dashboard_id, key[:4]
    )
    return {"dashboard": removed}


class CalcBody(BaseModel):
    source: str = Field(default="s1", pattern=r"^s[1-8]$")
    message: str = Field(max_length=4000)
    base_version: int = Field(ge=1)
    model: str | None = Field(default=None, max_length=120)


@router.post("/dashboards/{dashboard_id}/calcs/from-words")
async def calc_from_words(
    dashboard_id: uuid.UUID,
    body: CalcBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    state = request.app.state
    answer = await service.calc_from_words(
        session, viewer, state.platform, state.settings, state.storage, dashboard_id,
        body.source, body.message, body.base_version, body.model,
    )  # fmt: skip
    if answer["dashboard"] is not None:
        await service.register(state.platform, viewer, answer["dashboard"])
    return answer


@router.post("/dashboards/{dashboard_id}/charts/{chart_id}/explain")
async def explain_chart(
    dashboard_id: uuid.UUID,
    chart_id: str,
    body: SummaryBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    state = request.app.state
    return await service.explain_chart(
        session, viewer, state.platform, state.settings, state.storage, dashboard_id,
        chart_id[:10], body.model,
    )  # fmt: skip


@router.get("/dashboards/{dashboard_id}/files/{key}/rows")
async def source_rows(
    dashboard_id: uuid.UUID,
    key: str,
    request: Request,
    search: str = Query(default="", max_length=200),
    offset: int = Query(default=0, ge=0, le=100_000_000),
    limit: int = Query(default=50, ge=1, le=200),
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return await service.source_rows(
        session, viewer, request.app.state.storage, dashboard_id, key[:4], search, offset, limit
    )


class LinkBody(BaseModel):
    main: str = Field(pattern=r"^s[1-8]$")
    other: str = Field(pattern=r"^s[1-8]$")
    on: list[tuple[str, str]] = Field(min_length=1, max_length=3)


@router.post("/dashboards/{dashboard_id}/files/link", status_code=201)
async def link_files(
    dashboard_id: uuid.UUID,
    body: LinkBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    state = request.app.state
    return await service.link_files(
        session, viewer, state.storage, dashboard_id, body.main, body.other,
        [(a[:200], b[:200]) for a, b in body.on], state.platform, state.settings,
    )  # fmt: skip


class StackBody(BaseModel):
    keys: list[str] = Field(min_length=2, max_length=8)


@router.post("/dashboards/{dashboard_id}/files/stack", status_code=201)
async def stack_files(
    dashboard_id: uuid.UUID,
    body: StackBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    state = request.app.state
    return await service.stack_files(
        session, viewer, state.storage, dashboard_id, [k[:4] for k in body.keys],
        state.platform, state.settings,
    )  # fmt: skip


# ---- Data prep (docs/spec.md sections 4.5 and 4.6) ----------------------------------------


class CleanAction(BaseModel):
    action: str = Field(max_length=20)
    field: str | None = Field(default=None, max_length=200)
    method: str | None = Field(default=None, max_length=10)
    value: str | int | float | bool | None = None


class CleanBody(BaseModel):
    actions: list[CleanAction] = Field(min_length=1, max_length=20)
    base_version: int


@router.get("/dashboards/{dashboard_id}/files/{key}/clean")
async def clean_suggestions(
    dashboard_id: uuid.UUID,
    key: str,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return await prep.clean_suggestions(
        session, viewer, request.app.state.storage, dashboard_id, key[:4]
    )


@router.post("/dashboards/{dashboard_id}/files/{key}/clean", status_code=201)
async def clean_file(
    dashboard_id: uuid.UUID,
    key: str,
    body: CleanBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    actions = [a.model_dump(exclude_none=True) for a in body.actions]
    return await prep.clean_file(
        session, viewer, request.app.state.storage, dashboard_id, key[:4], actions,
        body.base_version,
    )  # fmt: skip


@router.post("/dashboards/{dashboard_id}/relationships/check")
async def check_relationship(
    dashboard_id: uuid.UUID,
    body: LinkBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return await prep.check_relationship(
        session, viewer, request.app.state.storage, dashboard_id, body.main, body.other,
        [(a[:200], b[:200]) for a, b in body.on],
    )  # fmt: skip


@router.get("/templates")
async def templates(
    viewer: Viewer = Depends(get_viewer), session: AsyncSession = Depends(db)
) -> dict[str, Any]:
    return {"templates": await service.list_templates(session, viewer)}


@router.post("/templates", status_code=201)
async def save_template(
    body: TemplateBody, viewer: Viewer = Depends(get_viewer), session: AsyncSession = Depends(db)
) -> dict[str, Any]:
    template = await service.save_template(session, viewer, body.dashboard_id, body.name)
    return {"template": template}


@router.delete("/templates/{template_id}", status_code=204)
async def delete_template(
    template_id: uuid.UUID,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> Response:
    await service.delete_template(session, viewer, template_id)
    return Response(status_code=204)
