"""add_ct_ratio_to_devices (issue #297)

Revision ID: 9a48a30d4190
Revises: 6b7c8d9e0f1a
Create Date: 2026-11-25 09:22:02.745815

Agrega la relación de transformación de corriente (ct_ratio) directamente en la tabla devices:
- ct_ratio: NUMERIC(10, 4), nullable=True
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9a48a30d4190"
down_revision: str | Sequence[str] | None = "6b7c8d9e0f1a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "devices"


def _tiene_columna(inspector: sa.Inspector, tabla: str, columna: str) -> bool:
    if not inspector.has_table(tabla):
        return False
    return any(c["name"] == columna for c in inspector.get_columns(tabla))


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLA):
        return
    if not _tiene_columna(inspector, TABLA, "ct_ratio"):
        op.add_column(TABLA, sa.Column("ct_ratio", sa.Numeric(10, 4), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLA):
        return
    if _tiene_columna(inspector, TABLA, "ct_ratio"):
        op.drop_column(TABLA, "ct_ratio")
