"""estados_entrada_automate.hora_confiable: marca de hora sin zona (issue #291)

Revision ID: 3a4b5c6d7e8f
Revises: 9b8c7d6e5f4a
Create Date: 2026-11-23 10:00:00.000000

Agrega una bandera a cada estado: `False` cuando el equipo mandó la hora sin zona y se interpretó
en `AUTOMATE_TZ`. Aditiva: las filas existentes quedan `True` (su hora ya se guardó tal cual).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3a4b5c6d7e8f"
down_revision: str | Sequence[str] | None = "9b8c7d6e5f4a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "estados_entrada_automate"
COLUMNA = "hora_confiable"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(TABLA):
        return
    if COLUMNA in {c["name"] for c in inspector.get_columns(TABLA)}:
        return
    op.add_column(TABLA, sa.Column(COLUMNA, sa.Boolean(), server_default=sa.true(), nullable=False))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(TABLA):
        return
    if COLUMNA in {c["name"] for c in inspector.get_columns(TABLA)}:
        op.drop_column(TABLA, COLUMNA)
