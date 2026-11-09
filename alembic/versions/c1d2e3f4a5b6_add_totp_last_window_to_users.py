"""add totp_last_window to users

Revision ID: c1d2e3f4a5b6
Revises: 7ccf8a9bcd41
Create Date: 2026-11-09 13:15:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c1d2e3f4a5b6"
down_revision: str | Sequence[str] | None = "7ccf8a9bcd41"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_cols = {c["name"] for c in inspector.get_columns("users")}

    if "totp_last_window" not in existing_cols:
        op.add_column("users", sa.Column("totp_last_window", sa.Integer(), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_cols = {c["name"] for c in inspector.get_columns("users")}

    if "totp_last_window" in existing_cols:
        op.drop_column("users", "totp_last_window")
