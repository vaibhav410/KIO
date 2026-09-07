"""Public explorer: public_repo_analysis, contribution_opportunities [FR-F1..F4]

Revision ID: 0002
Revises: 0001
Create Date: 2026-09-04
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "public_repo_analysis",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("repo_url", sa.String(300), nullable=False),
        sa.Column("owner", sa.String(100), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("structure_json", JSON_TYPE, nullable=False),
        sa.Column("mind_map_data", JSON_TYPE, nullable=False),
        sa.Column("cached_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("repo_url", name="uq_public_repo_analysis_repo_url"),
    )
    op.create_index("ix_public_repo_analysis_cached_at", "public_repo_analysis", ["cached_at"])

    op.create_table(
        "contribution_opportunities",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "public_repo_id",
            sa.Uuid(),
            sa.ForeignKey("public_repo_analysis.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("issue_url", sa.String(500), nullable=False),
        sa.Column("difficulty", sa.String(20), nullable=False),
        sa.Column("skills_tags", JSON_TYPE, nullable=True),
        sa.Column("labels", JSON_TYPE, nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("comments", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at_github", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_contribution_opportunities_public_repo_id", "contribution_opportunities", ["public_repo_id"])
    op.create_index("ix_contribution_opportunities_difficulty", "contribution_opportunities", ["difficulty"])


def downgrade() -> None:
    op.drop_table("contribution_opportunities")
    op.drop_table("public_repo_analysis")
