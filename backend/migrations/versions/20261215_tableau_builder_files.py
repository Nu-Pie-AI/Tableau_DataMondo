"""Tableau Builder: dashboard_files, the other data files a dashboard uses (sources s2 to s8).

Revision ID: 20261215_tableau_builder_files
Revises: 20261214_tableau_builder_usage
Create Date: 2026-12-15 10:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261215_tableau_builder_files"
down_revision: str | None = "20261214_tableau_builder_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dashboard_files",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("dashboard_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("source_key", sa.String(length=4), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dashboard_id"], ["dashboards.id"],
            name=op.f("fk_dashboard_files_dashboard_id_dashboards"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"],
            name=op.f("fk_dashboard_files_dataset_id_datasets"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dashboard_files")),
        sa.UniqueConstraint(
            "dashboard_id", "source_key", name=op.f("uq_dashboard_files_dashboard_id")
        ),
    )  # fmt: skip
    for column in ("org_id", "dashboard_id", "dataset_id"):
        op.create_index(
            op.f(f"ix_dashboard_files_{column}"), "dashboard_files", [column], unique=False
        )


def downgrade() -> None:
    for column in ("dataset_id", "dashboard_id", "org_id"):
        op.drop_index(op.f(f"ix_dashboard_files_{column}"), table_name="dashboard_files")
    op.drop_table("dashboard_files")
