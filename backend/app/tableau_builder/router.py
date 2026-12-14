"""HTTP routes (docs/spec.md section 4). DataMondo forwards ``/api/v1/agents/tableau-builder/<path>``
here as ``/<path>``. Every route depends on ``get_viewer`` (or ``get_admin``), so a request
without a valid DataMondo pass never reaches the code below."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from datamondo_agent_kit import GatewayError
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Viewer, get_viewer
from app.core.exceptions import AppException
from app.tableau_builder import service

router = APIRouter()


async def db(request: Request) -> AsyncIterator[AsyncSession]:
    """One transaction per request: committed when the route returns, rolled back on error."""
    async with request.app.state.session_factory() as session, session.begin():
        yield session


class NoteBody(BaseModel):
    text: str = Field(max_length=4000)
    model: str | None = Field(default=None, max_length=120)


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


@router.get("/notes")
async def notes(
    limit: int = Query(default=100, ge=1, le=500),
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    return {"notes": await service.list_notes(session, viewer, limit)}


@router.post("/notes", status_code=201)
async def add_note(
    body: NoteBody,
    request: Request,
    viewer: Viewer = Depends(get_viewer),
    session: AsyncSession = Depends(db),
) -> dict[str, Any]:
    note = await service.add_note(
        session, viewer, request.app.state.platform, body.text, body.model,
        request.app.state.settings,
    )
    return {"note": note}


@router.delete("/notes/{note_id}", status_code=204)
async def delete_note(
    note_id: int, viewer: Viewer = Depends(get_viewer), session: AsyncSession = Depends(db)
) -> Response:
    await service.delete_note(session, viewer, note_id)
    return Response(status_code=204)
