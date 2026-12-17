"""Tableau Builder: design_templates, layouts and themes saved for an organization to reuse.

Revision ID: 20261217_tableau_builder_designs
Revises: 20261215_tableau_builder_files
Create Date: 2026-12-17 10:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261217_tableau_builder_designs"
down_revision: str | None = "20261215_tableau_builder_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "design_templates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("boxes", sa.JSON(), nullable=False),
        sa.Column("theme", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_design_templates")),
    )  # fmt: skip
    for column in ("org_id", "created_by"):
        op.create_index(
            op.f(f"ix_design_templates_{column}"), "design_templates", [column], unique=False
        )


def downgrade() -> None:
    for column in ("created_by", "org_id"):
        op.drop_index(op.f(f"ix_design_templates_{column}"), table_name="design_templates")
    op.drop_table("design_templates")
