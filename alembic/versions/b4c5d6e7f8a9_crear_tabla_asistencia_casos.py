"""Crea tabla asistencia_casos para la asistencia técnica a clientes (#321).

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
Create Date: 2026-12-23 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b4c5d6e7f8a9"
down_revision: str | Sequence[str] | None = "a3b4c5d6e7f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "asistencia_casos",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("planta_id", sa.String(length=64), nullable=False),
        sa.Column("dispositivo_id", sa.String(length=64), nullable=True),
        sa.Column("dispositivo_nombre", sa.String(length=100), nullable=True),
        sa.Column("motivo", sa.String(length=30), nullable=False),
        sa.Column("estado", sa.String(length=15), nullable=False),
        sa.Column("descripcion", sa.Text(), nullable=False),
        sa.Column("diagnostico_json", sa.JSON(), nullable=False),
        sa.Column("usuario_id", sa.String(length=36), nullable=False),
        sa.Column("clave_envio", sa.String(length=36), nullable=False),
        sa.Column("aviso", sa.String(length=15), nullable=False),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("usuario_id", "clave_envio", name="uq_asistencia_casos_usuario_clave"),
    )
    op.create_index("idx_asistencia_casos_planta_creado", "asistencia_casos", ["planta_id", "creado_en"], unique=False)
    op.create_index("idx_asistencia_casos_estado_creado", "asistencia_casos", ["estado", "creado_en"], unique=False)


def downgrade() -> None:
    op.drop_table("asistencia_casos")
