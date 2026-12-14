"""Tableau Builder: ai_usage.item_id, the dashboard an AI call was for.

Revision ID: 20261214_tableau_builder_usage
Revises: 20261214_tableau_builder_sharing
Create Date: 2026-12-14 20:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261214_tableau_builder_usage"
down_revision: str | None = "20261214_tableau_builder_sharing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ai_usage", sa.Column("item_id", sa.Uuid(), nullable=True))
    op.create_index(op.f("ix_ai_usage_item_id"), "ai_usage", ["item_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_ai_usage_item_id"), table_name="ai_usage")
    op.drop_column("ai_usage", "item_id")
