"""feat_facturas_distribuidora_sql

Revision ID: 7ccf8a9bcd41
Revises: dd75c7afde70
Create Date: 2026-11-09 00:01:06.773153
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7ccf8a9bcd41"
down_revision: str | Sequence[str] | None = "dd75c7afde70"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Crea la tabla facturas_distribuidora."""
    op.create_table(
        "facturas_distribuidora",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True, nullable=False),
        sa.Column("distribuidora", sa.String(length=50), nullable=False),
        sa.Column("organizacion_id", sa.String(length=50), nullable=False),
        sa.Column("planta_id", sa.String(length=100), nullable=False),
        sa.Column("acometida_id", sa.String(length=100), nullable=False),
        sa.Column("periodo_facturacion", sa.String(length=7), nullable=False),
        sa.Column("numero_liquidacion", sa.String(length=100), nullable=True),
        sa.Column("fecha_emision", sa.Date(), nullable=True),
        sa.Column("fecha_vencimiento", sa.Date(), nullable=True),
        sa.Column("csc_kw", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("adquirida_kw", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("consumo_kwh_punta", sa.Numeric(precision=12, scale=2), server_default="0.00", nullable=False),
        sa.Column("consumo_kwh_valle", sa.Numeric(precision=12, scale=2), server_default="0.00", nullable=False),
        sa.Column("consumo_kwh_resto", sa.Numeric(precision=12, scale=2), server_default="0.00", nullable=False),
        sa.Column("cargos_potencia_ars", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("cargos_energia_ars", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("recargo_exceso_ars", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "penalizacion_reactiva_ars", sa.Numeric(precision=14, scale=2), server_default="0.00", nullable=False
        ),
        sa.Column("otros_cargos_impuestos_ars", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("total_facturado_ars", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("metodo_ingesta", sa.String(length=50), nullable=False),
        sa.Column("archivo_adjunto_hash", sa.String(length=64), nullable=True),
        sa.Column("creado_en", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "organizacion_id",
            "planta_id",
            "acometida_id",
            "periodo_facturacion",
            name="uq_facturas_distribuidora_org_planta_acometida_periodo",
        ),
    )
    op.create_index(
        "idx_facturas_distribuidora_planta_periodo",
        "facturas_distribuidora",
        ["planta_id", "periodo_facturacion"],
        unique=False,
    )


def downgrade() -> None:
    """Elimina la tabla facturas_distribuidora."""
    op.drop_index("idx_facturas_distribuidora_planta_periodo", table_name="facturas_distribuidora")
    op.drop_table("facturas_distribuidora")
