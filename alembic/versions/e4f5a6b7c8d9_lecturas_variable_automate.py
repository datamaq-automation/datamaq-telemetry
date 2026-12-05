"""lecturas_variable_automate: valores crudos de data/up del Automate (issues #540 y #546)

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-12-05 21:00:00.000000

Tabla nueva. La producción se deriva de estas filas al consultarlas; `produccion_automate` (conteo por
flancos) queda como está.

Aditiva: no altera datos existentes. Riesgo bajo.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e4f5a6b7c8d9"
down_revision: str | Sequence[str] | None = "d3e4f5a6b7c8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "lecturas_variable_automate"
UNICO = "uq_lecturas_variable_automate"


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLA):
        return
    op.create_table(
        TABLA,
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(36), nullable=False),
        sa.Column("variable_id", sa.Integer(), nullable=False),
        sa.Column("t_utc", sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"), nullable=False),
        sa.Column("valor", sa.Double(), nullable=False),
        sa.Column("hora_confiable", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("recibido_en", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("device_id", "variable_id", "t_utc", "valor", name=UNICO),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLA):
        op.drop_table(TABLA)
