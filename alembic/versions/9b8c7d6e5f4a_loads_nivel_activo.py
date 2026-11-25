"""loads.nivel_activo: nivel lógico de un contacto NA por canal (issue #289)

Revision ID: 9b8c7d6e5f4a
Revises: 4f5a6b7c8d9e
Create Date: 2026-11-22 12:00:00.000000

Un contacto NA cableado al canal puede leerse como 1 o como 0 según el cableado. `nivel_activo`
indica qué nivel crudo significa «contacto cerrado / motor en marcha». Por defecto, 1.

Riesgo sobre datos existentes: agrega una columna NOT NULL con default 1. Las filas existentes quedan
con 1, que es el comportamiento actual. No hay reescritura de datos.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9b8c7d6e5f4a"
down_revision: str | Sequence[str] | None = "4f5a6b7c8d9e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "loads"
COLUMNA = "nivel_activo"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(TABLA):
        return
    if COLUMNA in {c["name"] for c in inspector.get_columns(TABLA)}:
        return
    op.add_column(TABLA, sa.Column(COLUMNA, sa.SmallInteger(), server_default="1", nullable=False))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(TABLA):
        return
    if COLUMNA in {c["name"] for c in inspector.get_columns(TABLA)}:
        op.drop_column(TABLA, COLUMNA)
