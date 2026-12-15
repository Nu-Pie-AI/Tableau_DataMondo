"""Uploads sent in pieces (docs/spec.md section 4).

DataMondo refuses requests above a size it sets per agent (under 2 MB for this one), so the
screen sends a large file as numbered pieces, then names the upload instead of sending a file.
Pieces live under ``org/<org>/uploads/<user>/<upload>/`` until the file is read, at most a day.
Only the person who started an upload can add to it or use it; another person's or another
organization's upload is "not found".
"""

from __future__ import annotations

import datetime as dt
import time
import uuid
from pathlib import Path

from app.auth import Viewer
from app.core.exceptions import AppException
from app.tableau_builder.storage import Storage

MAX_PIECE = 1024 * 1024  # the screen sends 512 KB; DataMondo passes this much
MAX_PIECES = 400
KEEP = dt.timedelta(days=1)
NOT_FOUND = AppException("upload_not_found", "This upload is gone. Drop the file again.", 404)


def user_dir(storage: Storage, viewer: Viewer) -> Path:
    return storage.org_dir(viewer.org_id) / "uploads" / str(viewer.user_id)


def folder(storage: Storage, viewer: Viewer, upload_id: uuid.UUID) -> Path:
    return user_dir(storage, viewer) / str(upload_id)


def start(storage: Storage, viewer: Viewer) -> uuid.UUID:
    """A new, empty upload. Clears this person's uploads older than a day."""
    mine = user_dir(storage, viewer)
    if mine.exists():
        cutoff = time.time() - KEEP.total_seconds()
        for old in mine.iterdir():
            if old.stat().st_mtime < cutoff:
                storage.remove(old)
    upload_id = uuid.uuid4()
    folder(storage, viewer, upload_id).mkdir(parents=True)
    return upload_id


def add(
    storage: Storage, viewer: Viewer, upload_id: uuid.UUID, index: int, data: bytes, limit: int
) -> int:
    """Stores piece ``index`` (sending one again replaces it). Answers the bytes held so far."""
    place = folder(storage, viewer, upload_id)
    if not place.is_dir():
        raise NOT_FOUND
    if not 0 <= index < MAX_PIECES:
        raise AppException("piece_index", f"Pieces are numbered 0 to {MAX_PIECES - 1}.", 422)
    if len(data) > MAX_PIECE:
        raise AppException("piece_too_large", "A piece is at most 1 MB.", 413)
    target = place / f"{index:05d}.part"
    others = sum(p.stat().st_size for p in place.glob("*.part") if p != target)
    if others + len(data) > limit:
        storage.remove(place)
        raise AppException(
            "file_too_large", f"The file is larger than {limit // (1024 * 1024)} MB.", 413
        )
    target.write_bytes(data)
    return others + len(data)


def take(storage: Storage, viewer: Viewer, upload_id: uuid.UUID) -> bytes:
    """The whole file, pieces 0 to n in order, and the upload removed. A gap is refused."""
    place = folder(storage, viewer, upload_id)
    if not place.is_dir():
        raise NOT_FOUND
    parts = sorted(place.glob("*.part"))
    if not parts or [int(p.stem) for p in parts] != list(range(len(parts))):
        raise AppException("upload_incomplete", "Part of the file didn't arrive. Try again.", 422)
    try:
        return b"".join(p.read_bytes() for p in parts)
    finally:
        storage.remove(place)
