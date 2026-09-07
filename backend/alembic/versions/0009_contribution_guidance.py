"""Opportunities keep an issue body excerpt and cached guidance [FR-F6]

Both columns are additive and nullable, so existing cached analyses stay valid and simply
refill on their next 24 h refresh.

Revision ID: 0009
Revises: 0008
Create Date: 2026-09-07
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("contribution_opportunities") as batch:
        batch.add_column(sa.Column("body_excerpt", sa.Text(), nullable=True))
        batch.add_column(sa.Column("guidance_json", JSON_TYPE, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("contribution_opportunities") as batch:
        batch.drop_column("guidance_json")
        batch.drop_column("body_excerpt")
