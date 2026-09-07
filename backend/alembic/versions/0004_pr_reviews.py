"""PR reviews + findings [FR-C1, FR-C2, FR-C3, FR-C6, FR-C7]

Revision ID: 0004
Revises: 0003
Create Date: 2026-09-04
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "pr_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("repo_id", sa.Uuid(), sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("pr_title", sa.String(500), nullable=True),
        sa.Column("pr_url", sa.String(500), nullable=True),
        sa.Column("head_sha", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("ai_comments_json", JSON_TYPE, nullable=False),
        sa.Column("model", sa.String(100), nullable=True),
        sa.Column("prompt_version", sa.String(40), nullable=True),
        sa.Column("context_quality", sa.String(16), nullable=True),
        sa.Column("tokens_prompt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_completion", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("dropped_findings", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("posted_comment_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_pr_reviews_repo_id", "pr_reviews", ["repo_id"])
    op.create_index("ix_pr_reviews_user_id", "pr_reviews", ["user_id"])
    op.create_index("ix_pr_reviews_status", "pr_reviews", ["status"])
    op.create_index("ix_pr_reviews_repo_pr", "pr_reviews", ["repo_id", "pr_number"])

    op.create_table(
        "pr_findings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("pr_review_id", sa.Uuid(), sa.ForeignKey("pr_reviews.id", ondelete="CASCADE"), nullable=False),
        sa.Column("file_path", sa.String(500), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=True),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("issue_type", sa.String(64), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("explanation_json", JSON_TYPE, nullable=False),
        sa.Column("context_json", JSON_TYPE, nullable=True),
        sa.Column("suggested_fix", sa.Text(), nullable=True),
        sa.Column("needs_verification", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_pr_findings_pr_review_id", "pr_findings", ["pr_review_id"])
    op.create_index("ix_pr_findings_severity", "pr_findings", ["severity"])
    op.create_index("ix_pr_findings_status", "pr_findings", ["status"])


def downgrade() -> None:
    op.drop_table("pr_findings")
    op.drop_table("pr_reviews")
