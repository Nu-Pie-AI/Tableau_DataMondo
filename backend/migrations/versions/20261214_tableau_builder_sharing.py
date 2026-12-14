"""Tableau Builder: sharing (dashboards.shared_with_org, dashboard_shares) and people.

Revision ID: 20261214_tableau_builder_sharing
Revises: 20261214_tableau_builder_initial
Create Date: 2026-12-14 16:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261214_tableau_builder_sharing"
down_revision: str | None = "20261214_tableau_builder_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "dashboards",
        sa.Column("shared_with_org", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_table(
        "dashboard_shares",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("dashboard_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dashboard_id"],
            ["dashboards.id"],
            name=op.f("fk_dashboard_shares_dashboard_id_dashboards"),
            ondelete="CASCADE",
        ),  # fmt: skip
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dashboard_shares")),
        sa.UniqueConstraint(
            "dashboard_id", "user_id", name=op.f("uq_dashboard_shares_dashboard_id")
        ),
    )
    for column in ("org_id", "dashboard_id", "user_id"):
        op.create_index(
            op.f(f"ix_dashboard_shares_{column}"), "dashboard_shares", [column], unique=False
        )
    op.create_table(
        "people",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("org_id", "user_id", name=op.f("pk_people")),
    )
    op.create_index(op.f("ix_people_user_id"), "people", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_people_user_id"), table_name="people")
    op.drop_table("people")
    for column in ("user_id", "dashboard_id", "org_id"):
        op.drop_index(op.f(f"ix_dashboard_shares_{column}"), table_name="dashboard_shares")
    op.drop_table("dashboard_shares")
    op.drop_column("dashboards", "shared_with_org")
