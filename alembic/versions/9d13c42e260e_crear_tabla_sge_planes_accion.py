"""Crea tabla sge_planes_accion para planes de acción energéticos PDCA (#343).

Revision ID: 9d13c42e260e
Revises: 349a1b2c3d4e
Create Date: 2026-12-06 21:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "9d13c42e260e"
down_revision: str | Sequence[str] | None = "349a1b2c3d4e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("sge_planes_accion"):
        return
    op.create_table(
        "sge_planes_accion",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("planta_id", sa.String(length=64), nullable=False),
        sa.Column("organizacion_id", sa.String(length=36), nullable=False),
        sa.Column("titulo", sa.String(length=200), nullable=False),
        sa.Column("descripcion", sa.Text(), nullable=False),
        sa.Column("meta_ahorro_kwh", sa.Float(), nullable=False),
        sa.Column("responsable", sa.String(length=150), nullable=False),
        sa.Column("fecha_inicio", sa.Date(), nullable=True),
        sa.Column("fecha_objetivo", sa.Date(), nullable=True),
        sa.Column("estado", sa.String(length=30), nullable=False),
        sa.Column("hitos_json", sa.JSON(), nullable=False),
        sa.Column("ahorro_verificado_kwh", sa.Float(), nullable=True),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_sge_planes_planta_estado", "sge_planes_accion", ["planta_id", "estado"], unique=False)
    op.create_index("idx_sge_planes_org", "sge_planes_accion", ["organizacion_id"], unique=False)


def downgrade() -> None:
    op.drop_index("idx_sge_planes_org", table_name="sge_planes_accion")
    op.drop_index("idx_sge_planes_planta_estado", table_name="sge_planes_accion")
    op.drop_table("sge_planes_accion")
