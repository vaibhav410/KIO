"""Connections learn OAuth: who authorised, what was picked, whether it still works [ADR-0015]

Additive and nullable apart from two columns that get server defaults, so every existing
row - the manual webhook / token connections from 0011 - keeps working unchanged and reads
as `auth_method = manual`, `status = active`.

Revision ID: 0012
Revises: 0011
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("connections") as batch:
        batch.add_column(
            sa.Column("auth_method", sa.String(length=16), nullable=False, server_default="manual")
        )
        batch.add_column(
            sa.Column("status", sa.String(length=24), nullable=False, server_default="active")
        )
        batch.add_column(sa.Column("external_account_id", sa.String(length=120), nullable=True))
        batch.add_column(sa.Column("external_account_name", sa.String(length=200), nullable=True))
        batch.add_column(sa.Column("selected_resource_id", sa.String(length=120), nullable=True))
        batch.add_column(
            sa.Column("selected_resource_name", sa.String(length=200), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("connections") as batch:
        batch.drop_column("selected_resource_name")
        batch.drop_column("selected_resource_id")
        batch.drop_column("external_account_name")
        batch.drop_column("external_account_id")
        batch.drop_column("status")
        batch.drop_column("auth_method")
