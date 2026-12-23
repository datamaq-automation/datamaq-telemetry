"""Crea las tablas de las conversaciones de asistencia (#325).

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-12-23 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d6e7f8a9b0c1"
down_revision: str | Sequence[str] | None = "c5d6e7f8a9b0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("asistencia_casos", sa.Column("resuelto_en", sa.DateTime(), nullable=True))
    op.add_column("asistencia_casos", sa.Column("origen", sa.String(length=12), nullable=True))
    # Hasta esta versión, lo único que actualizaba un caso era el cambio de estado.
    op.execute("UPDATE asistencia_casos SET resuelto_en = actualizado_en WHERE estado = 'resuelto'")
    op.create_table(
        "asistencia_conversaciones",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("caso_id", sa.String(length=36), nullable=True),
        sa.Column("usuario_id", sa.String(length=36), nullable=False),
        sa.Column("en_curso_de", sa.String(length=36), nullable=True),
        sa.Column("atiende", sa.String(length=10), nullable=False),
        sa.Column("guion_json", sa.JSON(), nullable=True),
        sa.Column("creada_en", sa.DateTime(), nullable=False),
        sa.Column("actualizada_en", sa.DateTime(), nullable=False),
        sa.Column("cerrada_en", sa.DateTime(), nullable=True),
        sa.Column("chatwoot_conversacion_id", sa.BigInteger(), nullable=True),
        sa.Column("chatwoot_estado", sa.String(length=15), nullable=True),
        sa.Column("chatwoot_primer_mensaje_id", sa.BigInteger(), nullable=True),
        sa.Column("fallos", sa.Integer(), nullable=False),
        sa.Column("proximo_intento_en", sa.DateTime(), nullable=True),
        sa.Column("correo_mensaje_id", sa.BigInteger(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("caso_id", name="uq_asistencia_conversaciones_caso"),
        sa.UniqueConstraint("en_curso_de", name="uq_asistencia_conversaciones_en_curso"),
    )
    op.create_index("idx_asistencia_conversaciones_proximo", "asistencia_conversaciones", ["proximo_intento_en"])
    op.create_table(
        "asistencia_mensajes",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("conversacion_id", sa.String(length=36), nullable=False),
        sa.Column("autor", sa.String(length=10), nullable=False),
        sa.Column("usuario_id", sa.String(length=36), nullable=True),
        sa.Column("clave_envio", sa.String(length=36), nullable=True),
        sa.Column("texto", sa.Text(), nullable=False),
        sa.Column("opciones_json", sa.JSON(), nullable=True),
        sa.Column("entrega", sa.String(length=10), nullable=False),
        sa.Column("chatwoot_mensaje_id", sa.BigInteger(), nullable=True),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("usuario_id", "clave_envio", name="uq_asistencia_mensajes_usuario_clave"),
        sa.UniqueConstraint("conversacion_id", "chatwoot_mensaje_id", name="uq_asistencia_mensajes_chatwoot"),
    )
    op.create_table(
        "asistencia_lecturas",
        sa.Column("conversacion_id", sa.String(length=36), nullable=False),
        sa.Column("usuario_id", sa.String(length=36), nullable=False),
        sa.Column("hasta_mensaje_id", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("conversacion_id", "usuario_id"),
    )


def downgrade() -> None:
    op.drop_table("asistencia_lecturas")
    op.drop_table("asistencia_mensajes")
    op.drop_table("asistencia_conversaciones")
    op.drop_column("asistencia_casos", "origen")
    op.drop_column("asistencia_casos", "resuelto_en")
