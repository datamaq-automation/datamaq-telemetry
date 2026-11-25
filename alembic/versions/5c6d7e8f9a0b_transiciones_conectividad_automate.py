"""transiciones_conectividad_automate: tabla de transiciones de conectividad del Automate (issue #292, Punto G)

Revision ID: 5c6d7e8f9a0b
Revises: 4b5c6d7e8f9a
Create Date: 2026-11-23 12:35:00.000000

Tabla nueva aditiva. Registra exclusivamente los cambios de flanco de conectividad (ONLINE / OFFLINE)
para permitir el cálculo determinista de cobertura y soporte fail-closed en la verdad de terreno NILM.

Tabla nueva: no altera datos existentes. Riesgo bajo.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5c6d7e8f9a0b"
down_revision: str | Sequence[str] | None = "4b5c6d7e8f9a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "transiciones_conectividad_automate"
UNICO = "uq_transiciones_conectividad_dev_t"


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLA):
        return
    op.create_table(
        TABLA,
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(36), nullable=False),
        sa.Column("estado", sa.String(10), nullable=False),
        sa.Column("t_utc", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=False),
        sa.Column("origen", sa.String(20), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("device_id", "t_utc", name=UNICO),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLA):
        op.drop_table(TABLA)
