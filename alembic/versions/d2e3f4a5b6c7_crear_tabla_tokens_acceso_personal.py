"""crear tabla tokens_acceso_personal

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-11-09 19:50:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d2e3f4a5b6c7"
down_revision: str | Sequence[str] | None = "c1d2e3f4a5b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()

    if "tokens_acceso_personal" not in tables:
        op.create_table(
            "tokens_acceso_personal",
            sa.Column("id", sa.String(36), nullable=False),
            sa.Column("usuario_id", sa.String(36), nullable=False),
            sa.Column("nombre", sa.String(100), nullable=False),
            sa.Column("prefijo", sa.String(16), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("scope", sa.String(50), server_default="mcp:read", nullable=False),
            sa.Column("ultimo_uso_en", sa.DateTime(timezone=True), nullable=True),
            sa.Column("expira_en", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revocado_en", sa.DateTime(timezone=True), nullable=True),
            sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["usuario_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "idx_tokens_pat_prefijo_estado",
            "tokens_acceso_personal",
            ["prefijo", "revocado_en", "expira_en"],
        )
        op.create_index(
            "idx_tokens_pat_usuario",
            "tokens_acceso_personal",
            ["usuario_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()

    if "tokens_acceso_personal" in tables:
        op.drop_index("idx_tokens_pat_usuario", table_name="tokens_acceso_personal")
        op.drop_index("idx_tokens_pat_prefijo_estado", table_name="tokens_acceso_personal")
        op.drop_table("tokens_acceso_personal")
