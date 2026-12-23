"""Agrega device_alerts.aviso_correo: estado del correo de medidor sin comunicación (#322).

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
Create Date: 2026-12-23 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c5d6e7f8a9b0"
down_revision: str | Sequence[str] | None = "b4c5d6e7f8a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("device_alerts", sa.Column("aviso_correo", sa.String(length=30), nullable=True))


def downgrade() -> None:
    op.drop_column("device_alerts", "aviso_correo")
