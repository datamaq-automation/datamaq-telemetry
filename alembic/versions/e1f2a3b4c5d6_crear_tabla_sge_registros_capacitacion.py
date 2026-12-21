"""Crea tabla sge_registros_capacitacion con alcance por organización (ISO 50001 §7.2 / #269).

Revision ID: e1f2a3b4c5d6
Revises: d9e0f1a2b3c4
Create Date: 2026-12-20 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e1f2a3b4c5d6"
down_revision: str | Sequence[str] | None = "d9e0f1a2b3c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("sge_registros_capacitacion"):
        return
    op.create_table(
        "sge_registros_capacitacion",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organizacion_id", sa.String(length=36), nullable=True),
        sa.Column("usuario_id", sa.String(length=100), nullable=False),
        sa.Column("articulo_id", sa.String(length=100), nullable=False),
        sa.Column("rol_usuario", sa.String(length=50), nullable=False),
        sa.Column("fecha_completado", sa.DateTime(), nullable=False),
        sa.Column("version_doc", sa.String(length=50), nullable=False),
        sa.Column("comentarios", sa.Text(), nullable=True),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_sge_cap_org", "sge_registros_capacitacion", ["organizacion_id"], unique=False)
    op.create_index(
        "uq_sge_cap_usuario_articulo",
        "sge_registros_capacitacion",
        ["usuario_id", "articulo_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_sge_cap_usuario_articulo", table_name="sge_registros_capacitacion")
    op.drop_index("idx_sge_cap_org", table_name="sge_registros_capacitacion")
    op.drop_table("sge_registros_capacitacion")
