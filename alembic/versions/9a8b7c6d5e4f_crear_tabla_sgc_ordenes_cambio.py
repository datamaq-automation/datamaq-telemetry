"""Crea tabla sgc_ordenes_cambio para cambios post-homologación SGC (#269).

Revision ID: 9a8b7c6d5e4f
Revises: e1f2a3b4c5d6
Create Date: 2026-12-20 17:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "9a8b7c6d5e4f"
down_revision: str | Sequence[str] | None = "e1f2a3b4c5d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("sgc_ordenes_cambio"):
        return
    op.create_table(
        "sgc_ordenes_cambio",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("planta_id", sa.String(length=64), nullable=False),
        sa.Column("dispositivo_id", sa.String(length=64), nullable=False),
        sa.Column("motivo", sa.String(length=500), nullable=False),
        sa.Column("autorizado_por", sa.String(length=150), nullable=False),
        sa.Column("creada_en", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_sgc_oc_planta", "sgc_ordenes_cambio", ["planta_id"], unique=False)


def downgrade() -> None:
    op.drop_index("idx_sgc_oc_planta", table_name="sgc_ordenes_cambio")
    op.drop_table("sgc_ordenes_cambio")
