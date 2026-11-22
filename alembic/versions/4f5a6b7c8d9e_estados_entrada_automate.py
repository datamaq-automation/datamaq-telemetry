"""estados_entrada_automate: cambios de entradas digitales del Automate 24V-4M (issue #289)

Revision ID: 4f5a6b7c8d9e
Revises: 7c1d2e3f4a5b
Create Date: 2026-11-22 11:00:00.000000

Tabla nueva. Es la verdad de terreno de los contactores: una fila por cada cambio de nivel de
un canal (y el primer estado observado), con la marca de tiempo del equipo en UTC con
milisegundos. No toca `load_activity_intervals` ni la unicidad de intervalos.

Crear una tabla nueva no altera datos existentes. Riesgo bajo.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4f5a6b7c8d9e"
down_revision: str | Sequence[str] | None = "7c1d2e3f4a5b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "estados_entrada_automate"
UNICO = "uq_estados_entrada_automate"


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLA):
        return
    op.create_table(
        TABLA,
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(36), nullable=False),
        sa.Column("canal", sa.SmallInteger(), nullable=False),
        sa.Column("valor", sa.Boolean(), nullable=False),
        # Milisegundos: DATETIME(3) en MySQL. En SQLite el valor se guarda tal cual.
        sa.Column("t_utc", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=False),
        sa.Column("fuente", sa.String(10), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=True),
        sa.Column("recibido_en", sa.DateTime(), nullable=False),
        sa.Column("desvio_reloj", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("device_id", "canal", "t_utc", name=UNICO),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLA):
        op.drop_table(TABLA)
