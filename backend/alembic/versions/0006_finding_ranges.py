"""Findings carry an exact line range and the corrected code [FR-C3 ext, inline review UI]

Revision ID: 0006
Revises: 0005
Create Date: 2026-09-05
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("pr_findings") as batch:
        batch.add_column(sa.Column("end_line", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("fixed_code", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("pr_findings") as batch:
        batch.drop_column("fixed_code")
        batch.drop_column("end_line")
