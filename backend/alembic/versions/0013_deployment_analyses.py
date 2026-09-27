"""Deployment Failure Analysis: a cache table for the AI diagnosis of a failed deployment.

Keyed on (deployment_id, failure_signature) so a deployment that fails again with a
different error is analysed fresh rather than shown a stale diagnosis. New table, touches
nothing existing.

Revision ID: 0013
Revises: 0012
Create Date: 2026-09-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "deployment_analyses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False, server_default="vercel"),
        sa.Column("deployment_id", sa.String(length=120), nullable=False),
        sa.Column("failure_signature", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("likely_cause", sa.Text(), nullable=True),
        sa.Column("confidence", sa.String(length=8), nullable=True),
        sa.Column("evidence_json", JSON_TYPE, nullable=False, server_default="[]"),
        sa.Column("source_file", sa.String(length=400), nullable=True),
        sa.Column("source_line", sa.Integer(), nullable=True),
        sa.Column("source_column", sa.Integer(), nullable=True),
        sa.Column("suggested_action", sa.Text(), nullable=True),
        sa.Column("related_files_json", JSON_TYPE, nullable=False, server_default="[]"),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("prompt_version", sa.String(length=40), nullable=True),
        sa.Column("llm_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_deployment_analyses_user_id", "deployment_analyses", ["user_id"])
    op.create_index(
        "ix_deployment_analyses_deployment_id", "deployment_analyses", ["deployment_id"]
    )
    op.create_index(
        "uq_deployment_analyses_deployment_signature",
        "deployment_analyses",
        ["deployment_id", "failure_signature"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_deployment_analyses_deployment_signature", table_name="deployment_analyses"
    )
    op.drop_index("ix_deployment_analyses_deployment_id", table_name="deployment_analyses")
    op.drop_index("ix_deployment_analyses_user_id", table_name="deployment_analyses")
    op.drop_table("deployment_analyses")
