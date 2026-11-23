"""produccion_automate: contador de producción del Automate persistido (issue #291)

Revision ID: 4b5c6d7e8f9a
Revises: 3a4b5c6d7e8f
Create Date: 2026-11-23 11:00:00.000000

Tabla nueva. Una fila por cada flanco contado en un canal de producción (en Madygraf, P1: bolsas).
`acumulado` es el total hasta ese instante, así la producción no se pierde al reiniciar el proceso.

Tabla nueva: no altera datos existentes. Riesgo bajo.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4b5c6d7e8f9a"
down_revision: str | Sequence[str] | None = "3a4b5c6d7e8f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "produccion_automate"
UNICO = "uq_produccion_automate_dev_canal_t"


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLA):
        return
    op.create_table(
        TABLA,
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(36), nullable=False),
        sa.Column("canal", sa.SmallInteger(), nullable=False),
        sa.Column("t_utc", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=False),
        sa.Column("acumulado", sa.BigInteger(), nullable=False),
        sa.Column("fuente", sa.String(10), nullable=False),
        sa.Column("hora_confiable", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("recibido_en", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("device_id", "canal", "t_utc", name=UNICO),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLA):
        op.drop_table(TABLA)
