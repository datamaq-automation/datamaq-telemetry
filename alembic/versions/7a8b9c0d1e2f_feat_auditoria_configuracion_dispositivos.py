"""feat_auditoria_configuracion_dispositivos

Revision ID: 7a8b9c0d1e2f
Revises: 632f085941af
Create Date: 2026-11-15 00:30:00.000000

Crea la tabla auditoria_configuracion_dispositivos para la trazabilidad y auditoria
de cambios en calibración de transformadores de corriente y fasores en medidores.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7a8b9c0d1e2f"
down_revision: str | Sequence[str] | None = "632f085941af"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "auditoria_configuracion_dispositivos"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()

    if TABLA not in tables:
        op.create_table(
            TABLA,
            sa.Column(
                "id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                primary_key=True,
                autoincrement=True,
                nullable=False,
            ),
            sa.Column(
                "dispositivo_id",
                sa.String(36),
                sa.ForeignKey("devices.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("usuario_id", sa.String(100), nullable=False),
            sa.Column("campo_modificado", sa.String(50), nullable=False),
            sa.Column("valor_anterior", sa.Text(), nullable=True),
            sa.Column("valor_nuevo", sa.Text(), nullable=True),
            sa.Column("motivo", sa.Text(), nullable=False),
            sa.Column(
                "creado_en",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )
        op.create_index(
            "idx_auditoria_cfg_disp_creado",
            TABLA,
            ["dispositivo_id", "creado_en"],
        )
        op.create_index(
            "idx_auditoria_cfg_campo",
            TABLA,
            ["campo_modificado"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()

    if TABLA in tables:
        indices = [idx["name"] for idx in inspector.get_indexes(TABLA)]
        if "idx_auditoria_cfg_campo" in indices:
            op.drop_index("idx_auditoria_cfg_campo", table_name=TABLA)
        if "idx_auditoria_cfg_disp_creado" in indices:
            op.drop_index("idx_auditoria_cfg_disp_creado", table_name=TABLA)
        op.drop_table(TABLA)
