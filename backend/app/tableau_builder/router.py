"""HTTP routes (docs/spec.md section 4). DataMondo forwards
``/api/v1/agents/tableau-builder/<path>`` here as ``/<path>``. Every route depends on
``get_viewer``, so a request without a valid DataMondo pass never reaches the code below."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

from datamondo_agent_kit import GatewayError
from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Viewer, get_viewer
from app.core.exceptions import AppException
from app.tableau_builder import service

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


async def read_upload(file: UploadFile, limit: int) -> bytes:
    parts: list[bytes] = []
    size = 0
    while chunk := await file.read(CHUNK):
        size += len(chunk)
        if size > limit:
            raise AppException(
                "file_too_large", f"The file is larger than {limit // (1024 * 1024)} MB.", 413
            )
        parts.append(chunk)
    return b"".join(parts)


@router.post("/datasets", status_code=201)
async def upload(
    request: Request,
    file: UploadFile = File(...),
    sheet: str | None = Form(default=None, max_length=255),
    model: str | None = Form(default=None, max_length=120),
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    state = request.app.state
    service.ingest.extension_of(file.filename or "")  # refuse other types before reading
    data = await read_upload(file, state.settings.max_upload_bytes)
    first = service.ai_first_spec(session, viewer, state.platform, state.settings, model)
    return await service.create_dataset(
        session, viewer, state.storage, data, file.filename or "", sheet or None, first
    )


@router.get("/dashboards")
async def dashboards(
    viewer: Viewer = Depends(get_viewer), session: AsyncSession = Depends(db)
) -> dict[str, Any]:
    return {"dashboards": await service.list_dashboards(session, viewer)}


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


@router.post("/dashboards/{dashboard_id}/ops")
async def edit(
    dashboard_id: uuid.UUID,
    body: OpsBody,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return {
        "dashboard": await service.apply_ops(
            session, viewer, dashboard_id, body.ops, body.base_version
        )
    }


@router.post("/dashboards/{dashboard_id}/chat")
async def chat(
    dashboard_id: uuid.UUID,
    body: ChatBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    state = request.app.state
    return await service.chat(
        session, viewer, state.platform, state.settings, dashboard_id, body.message,
        body.chart_id, body.base_version, body.model,
    )  # fmt: skip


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
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return {"dashboard": await service.move_version(session, viewer, dashboard_id, -1)}


@router.post("/dashboards/{dashboard_id}/redo")
async def redo(
    dashboard_id: uuid.UUID,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return {"dashboard": await service.move_version(session, viewer, dashboard_id, 1)}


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
