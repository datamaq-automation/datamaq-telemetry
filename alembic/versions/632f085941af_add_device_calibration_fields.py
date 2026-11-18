"""add_device_calibration_fields

Revision ID: 632f085941af
Revises: d2e3f4a5b6c7
Create Date: 2026-11-14 23:37:59.613846

Agrega las 4 columnas de calibración a la tabla devices:
- orden_fases: VARCHAR(10), nullable=True (ej. 'R-S-T', 'R-T-S')
- invertido: BOOLEAN, nullable=False, server_default='0', default=False
- polaridad_ti: JSON, nullable=True (estructura de polaridad por fase)
- offsets_angulares: JSON, nullable=True (compensación fasorial por fase)
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "632f085941af"
down_revision: str | Sequence[str] | None = "d2e3f4a5b6c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "devices"


def _tiene_columna(inspector: sa.Inspector, tabla: str, columna: str) -> bool:
    if not inspector.has_table(tabla):
        return False
    return any(c["name"] == columna for c in inspector.get_columns(tabla))


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLA):
        return

    with op.batch_alter_table(TABLA) as batch:
        if not _tiene_columna(inspector, TABLA, "orden_fases"):
            batch.add_column(sa.Column("orden_fases", sa.String(10), nullable=True))
        if not _tiene_columna(inspector, TABLA, "invertido"):
            batch.add_column(sa.Column("invertido", sa.Boolean(), nullable=False, server_default="0", default=False))
        if not _tiene_columna(inspector, TABLA, "polaridad_ti"):
            batch.add_column(sa.Column("polaridad_ti", sa.JSON(), nullable=True))
        if not _tiene_columna(inspector, TABLA, "offsets_angulares"):
            batch.add_column(sa.Column("offsets_angulares", sa.JSON(), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLA):
        return

    with op.batch_alter_table(TABLA) as batch:
        if _tiene_columna(inspector, TABLA, "offsets_angulares"):
            batch.drop_column("offsets_angulares")
        if _tiene_columna(inspector, TABLA, "polaridad_ti"):
            batch.drop_column("polaridad_ti")
        if _tiene_columna(inspector, TABLA, "invertido"):
            batch.drop_column("invertido")
        if _tiene_columna(inspector, TABLA, "orden_fases"):
            batch.drop_column("orden_fases")
