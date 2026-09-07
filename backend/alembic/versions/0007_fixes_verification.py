"""Proposed fixes + verification results [FR-D1..D5, ADR-0006]

Revision ID: 0007
Revises: 0006
Create Date: 2026-09-05
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "proposed_fixes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("finding_id", sa.Uuid(), sa.ForeignKey("pr_findings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("review_id", sa.Uuid(), sa.ForeignKey("pr_reviews.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repo_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("diff", sa.Text(), nullable=False, server_default=""),
        sa.Column("edits_json", JSON_TYPE, nullable=False),
        sa.Column("affected_json", JSON_TYPE, nullable=False),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("apply_clean", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("apply_error", sa.Text(), nullable=True),
        sa.Column("model", sa.String(100), nullable=True),
        sa.Column("prompt_version", sa.String(40), nullable=True),
        sa.Column("tokens_prompt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_completion", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("base_ref", sa.String(200), nullable=True),
        sa.Column("head_sha", sa.String(64), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pushed_branch", sa.String(200), nullable=True),
        sa.Column("pushed_commit_sha", sa.String(64), nullable=True),
        sa.Column("pushed_pr_url", sa.String(500), nullable=True),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_proposed_fixes_finding_id", "proposed_fixes", ["finding_id"])
    op.create_index("ix_proposed_fixes_review_id", "proposed_fixes", ["review_id"])
    op.create_index("ix_proposed_fixes_user_id", "proposed_fixes", ["user_id"])

    op.create_table(
        "verification_results",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("fix_id", sa.Uuid(), sa.ForeignKey("proposed_fixes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("verdict", sa.String(16), nullable=False),
        sa.Column("stages_json", JSON_TYPE, nullable=False),
        sa.Column("test_command", sa.String(300), nullable=True),
        sa.Column("baseline_json", JSON_TYPE, nullable=True),
        sa.Column("after_json", JSON_TYPE, nullable=True),
        sa.Column("regressions_json", JSON_TYPE, nullable=False),
        sa.Column("rereview_json", JSON_TYPE, nullable=True),
        sa.Column("output", sa.Text(), nullable=False, server_default=""),
        sa.Column("workspace_id", sa.String(64), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_verification_results_fix_id", "verification_results", ["fix_id"])


def downgrade() -> None:
    op.drop_index("ix_verification_results_fix_id", table_name="verification_results")
    op.drop_table("verification_results")
    op.drop_index("ix_proposed_fixes_user_id", table_name="proposed_fixes")
    op.drop_index("ix_proposed_fixes_review_id", table_name="proposed_fixes")
    op.drop_index("ix_proposed_fixes_finding_id", table_name="proposed_fixes")
    op.drop_table("proposed_fixes")
