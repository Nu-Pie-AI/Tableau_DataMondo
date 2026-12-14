"""The table base and the tables every agent has. Feature tables live with their feature
(``app/tableau_builder/models.py``) and use the same ``Base``.

Tables are not schema-qualified: each connection's ``search_path`` is the agent schema
(``agent_tableau_builder``, or ``agent_tableau_builder_test`` in tests). Every row belongs to one
organization (``org_id``).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from datamondo_agent_kit.db import NAMING_CONVENTION
from sqlalchemy import Boolean, DateTime, Integer, MetaData, String, Uuid, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def org_column() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, nullable=False, index=True)


def created_column() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AiUsage(Base):
    """One row per AI call (``app/core/ai_step.py``): which step, which model, tokens, outcome.
    DataMondo bills the call; this is the agent's own record."""

    __tablename__ = "ai_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[uuid.UUID] = org_column()
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    step: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(60))
    # What the call was for, set by the feature (Tableau Builder: the dashboard).
    item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    created_at: Mapped[datetime] = created_column()
