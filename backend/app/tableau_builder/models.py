"""The example feature's table (docs/spec.md section 3). Replace it with your own.

New tables or columns need a migration: see CLAUDE.md, "Rules".
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, created_column, org_column


class Note(Base):
    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[uuid.UUID] = org_column()
    author_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    author_name: Mapped[str] = mapped_column(String(200), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # False when the AI could not be asked and the title is just the note's first words.
    ai_checked: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = created_column()
