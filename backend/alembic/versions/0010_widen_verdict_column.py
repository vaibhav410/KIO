"""Widen verification_results.verdict for PASS_WITH_PRE_EXISTING_FAILURES [FR-D3]

The column was VARCHAR(16), sized before the verdict set gained
PASS_WITH_PRE_EXISTING_FAILURES (31 characters). SQLite ignores VARCHAR lengths, so the test
suite never saw it; Postgres rejected the insert with StringDataRightTruncation and the whole
verification run was lost. Widening to 48 leaves room for the next verdict.

Widening a varchar is a metadata-only change in Postgres - no table rewrite, no data touched.

Revision ID: 0010
Revises: 0009
Create Date: 2026-09-07
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

NEW_LENGTH = 48
OLD_LENGTH = 16


def upgrade() -> None:
    with op.batch_alter_table("verification_results") as batch:
        batch.alter_column(
            "verdict",
            existing_type=sa.String(OLD_LENGTH),
            type_=sa.String(NEW_LENGTH),
            existing_nullable=False,
        )


def downgrade() -> None:
    # Rows written since the upgrade may not fit the old width; shorten them first so the
    # downgrade cannot fail halfway.
    op.execute(
        sa.text(
            "UPDATE verification_results SET verdict = 'PARTIAL' "
            f"WHERE length(verdict) > {OLD_LENGTH}"
        )
    )
    with op.batch_alter_table("verification_results") as batch:
        batch.alter_column(
            "verdict",
            existing_type=sa.String(NEW_LENGTH),
            type_=sa.String(OLD_LENGTH),
            existing_nullable=False,
        )
