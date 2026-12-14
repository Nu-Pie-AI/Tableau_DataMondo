"""The example feature's rules (docs/spec.md section 4). Every query is scoped to the
viewer's organization."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Viewer
from app.core.ai_step import run_ai_step
from app.core.config import Settings
from app.core.exceptions import AppException
from app.tableau_builder.ai import MAX_TITLE, SUMMARY
from app.tableau_builder.models import Note

MIN_TEXT = 10
MAX_TEXT = 2000


def note_view(note: Note, viewer: Viewer) -> dict[str, Any]:
    return {
        "id": note.id,
        "author": {"user_id": str(note.author_user_id), "display_name": note.author_name},
        "text": note.text,
        "title": note.title,
        "tags": note.tags,
        "ai_checked": note.ai_checked,
        "created_at": note.created_at.isoformat(),
        "can_delete": viewer.is_admin or note.author_user_id == viewer.user_id,
    }


def _first_words(text: str) -> str:
    title = " ".join(text.split()[:8])
    return title if len(title) <= MAX_TITLE else title[: MAX_TITLE - 1] + "…"


async def list_notes(session: AsyncSession, viewer: Viewer, limit: int) -> list[dict[str, Any]]:
    notes = await session.scalars(
        select(Note)
        .where(Note.org_id == viewer.org_id)
        .order_by(Note.created_at.desc(), Note.id.desc())
        .limit(limit)
    )
    return [note_view(n, viewer) for n in notes]


async def add_note(
    session: AsyncSession,
    viewer: Viewer,
    platform: Any,
    text: str,
    model: str | None,
    settings: Settings,
) -> dict[str, Any]:
    text = text.strip()
    if not MIN_TEXT <= len(text) <= MAX_TEXT:
        raise AppException(
            "note_length", f"Write between {MIN_TEXT} and {MAX_TEXT} characters.", 422
        )
    summary = await run_ai_step(
        session, viewer, platform, SUMMARY, text, model=model, settings=settings
    )
    note = Note(
        org_id=viewer.org_id,
        author_user_id=viewer.user_id,
        author_name=(viewer.name or "Unknown colleague")[:200],
        text=text,
        title=summary.title if summary else _first_words(text),
        tags=summary.tags if summary else [],
        ai_checked=summary is not None,
    )
    session.add(note)
    await session.flush()
    await session.refresh(note)
    return note_view(note, viewer)


async def delete_note(session: AsyncSession, viewer: Viewer, note_id: int) -> None:
    note = await session.get(Note, note_id)
    # Another organization's note is "not found", never "forbidden": it doesn't exist here.
    if note is None or note.org_id != viewer.org_id:
        raise AppException("note_not_found", "This note doesn't exist.", 404)
    if not (viewer.is_admin or note.author_user_id == viewer.user_id):
        raise AppException("not_your_note", "Only the author or an admin can delete it.", 403)
    await session.delete(note)
