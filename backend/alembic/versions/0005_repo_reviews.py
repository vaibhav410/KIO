"""Repository-level reviews: pr_number nullable, target_kind + scope_json [FR-C1 ext]

Revision ID: 0005
Revises: 0004
Create Date: 2026-09-05
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("pr_reviews") as batch:
        batch.alter_column("pr_number", existing_type=sa.Integer(), nullable=True)
        batch.add_column(
            sa.Column("target_kind", sa.String(8), nullable=False, server_default="pr")
        )
        batch.add_column(sa.Column("scope_json", JSON_TYPE, nullable=True))


def downgrade() -> None:
    op.execute("DELETE FROM pr_reviews WHERE pr_number IS NULL")
    with op.batch_alter_table("pr_reviews") as batch:
        batch.drop_column("scope_json")
        batch.drop_column("target_kind")
        batch.alter_column("pr_number", existing_type=sa.Integer(), nullable=False)
