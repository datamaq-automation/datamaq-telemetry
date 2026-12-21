"""Crea tabla sgc_puestas_en_servicio para SGC ISO 9001:2015 (#337).

Revision ID: b7c8d9e0f1a2
Revises: 9d13c42e260e
Create Date: 2026-12-07 03:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b7c8d9e0f1a2"
down_revision: str | Sequence[str] | None = "9d13c42e260e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("sgc_puestas_en_servicio"):
        return
    op.create_table(
        "sgc_puestas_en_servicio",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("orden_trabajo_id", sa.String(length=64), nullable=False),
        sa.Column("planta_id", sa.String(length=64), nullable=False),
        sa.Column("dispositivo_id", sa.String(length=64), nullable=False),
        sa.Column("responsable", sa.String(length=150), nullable=False),
        sa.Column("fecha_programada", sa.DateTime(), nullable=False),
        sa.Column("estado", sa.String(length=40), nullable=False),
        sa.Column("datos_json", sa.JSON(), nullable=False),
        sa.Column("sha256_acta", sa.String(length=64), nullable=True),
        sa.Column("creada_en", sa.DateTime(), nullable=False),
        sa.Column("actualizada_en", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_sgc_puestas_planta_estado", "sgc_puestas_en_servicio", ["planta_id", "estado"], unique=False)
    op.create_index("idx_sgc_puestas_dispositivo", "sgc_puestas_en_servicio", ["dispositivo_id"], unique=False)


def downgrade() -> None:
    op.drop_index("idx_sgc_puestas_dispositivo", table_name="sgc_puestas_en_servicio")
    op.drop_index("idx_sgc_puestas_planta_estado", table_name="sgc_puestas_en_servicio")
    op.drop_table("sgc_puestas_en_servicio")
