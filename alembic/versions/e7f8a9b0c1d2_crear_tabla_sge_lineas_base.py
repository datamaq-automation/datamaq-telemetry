"""Crea la tabla de líneas de base energéticas (0-datamaq-orquestador#293).

Nace vacía: la única línea cargada en el YAML es un dato de prueba y no se migra (decisión 2026-10-10).

Revision ID: e7f8a9b0c1d2
Revises: d6e7f8a9b0c1
Create Date: 2026-12-24 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e7f8a9b0c1d2"
down_revision: str | Sequence[str] | None = "d6e7f8a9b0c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sge_lineas_base",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("planta_id", sa.String(length=64), nullable=False),
        sa.Column("nodo_id", sa.String(length=64), nullable=False),
        sa.Column("vigente_de", sa.String(length=64), nullable=True),
        sa.Column("nombre", sa.String(length=150), nullable=False),
        sa.Column("sec_referencia_kwh_unidad", sa.Double(), nullable=False),
        sa.Column("potencia_base_kw", sa.Double(), nullable=False),
        sa.Column("periodo_referencia_desde", sa.Date(), nullable=False),
        sa.Column("periodo_referencia_hasta", sa.Date(), nullable=False),
        sa.Column("congelada_en", sa.Date(), nullable=False),
        sa.Column("autorizado_por", sa.String(length=150), nullable=False),
        sa.Column("tipo_fuente", sa.String(length=30), nullable=False),
        sa.Column("fuente", sa.Text(), nullable=False),
        sa.Column("unidades_producidas", sa.Double(), nullable=True),
        sa.Column("tolerancia_perdidas_pct", sa.Double(), nullable=False),
        sa.Column("reemplaza_a_id", sa.String(length=64), nullable=True),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("vigente_de", name="uq_sge_lineas_base_vigente"),
    )
    op.create_index("idx_sge_lineas_base_planta", "sge_lineas_base", ["planta_id"])


def downgrade() -> None:
    op.drop_table("sge_lineas_base")
