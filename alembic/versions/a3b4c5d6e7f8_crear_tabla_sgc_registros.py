"""Crea tabla sgc_registros para FR-15 y FR-17 del SGC (#260).

Revision ID: a3b4c5d6e7f8
Revises: f2a3b4c5d6e7
Create Date: 2026-12-22 22:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a3b4c5d6e7f8"
down_revision: str | Sequence[str] | None = "f2a3b4c5d6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sgc_registros",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tipo", sa.String(length=10), nullable=False),
        sa.Column("plantilla_version", sa.String(length=10), nullable=False),
        sa.Column("planta_id", sa.String(length=64), nullable=False),
        sa.Column("dispositivo_id", sa.String(length=64), nullable=False),
        sa.Column("estado", sa.String(length=15), nullable=False),
        sa.Column("datos_json", sa.JSON(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("creado_por", sa.String(length=150), nullable=False),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        sa.Column("cerrado_por", sa.String(length=150), nullable=True),
        sa.Column("cerrado_en", sa.DateTime(), nullable=True),
        sa.Column("motivo_no_liberado", sa.String(length=500), nullable=True),
        sa.Column("reemplaza_a_id", sa.String(length=36), nullable=True),
        sa.Column("motivo_reemplazo", sa.String(length=500), nullable=True),
        sa.ForeignKeyConstraint(["reemplaza_a_id"], ["sgc_registros.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_sgc_registros_planta_estado", "sgc_registros", ["planta_id", "estado"], unique=False)
    op.create_index("idx_sgc_registros_dispositivo", "sgc_registros", ["dispositivo_id"], unique=False)
    op.create_index("uq_sgc_registros_reemplaza_a", "sgc_registros", ["reemplaza_a_id"], unique=True)


def downgrade() -> None:
    # Los índices se van con la tabla: MySQL no deja quitar por separado el que respalda la clave foránea.
    op.drop_table("sgc_registros")
