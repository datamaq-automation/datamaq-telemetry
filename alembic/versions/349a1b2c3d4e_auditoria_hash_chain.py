"""Agrega cadena de hash inmutable (secuencia, hash_anterior, hash_registro) a audit_logs (#349).

Revision ID: 349a1b2c3d4e
Revises: f5a6b7c8d9e0
Create Date: 2026-12-06 19:50:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "349a1b2c3d4e"
down_revision: str | Sequence[str] | None = "f5a6b7c8d9e0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("audit_logs", sa.Column("secuencia", sa.Integer(), nullable=True))
    op.add_column("audit_logs", sa.Column("hash_anterior", sa.String(length=64), nullable=True))
    op.add_column("audit_logs", sa.Column("hash_registro", sa.String(length=64), nullable=True))
    op.create_index("ix_audit_logs_secuencia", "audit_logs", ["secuencia"], unique=False)
    op.create_index("ix_audit_logs_hash_registro", "audit_logs", ["hash_registro"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_audit_logs_hash_registro", table_name="audit_logs")
    op.drop_index("ix_audit_logs_secuencia", table_name="audit_logs")
    op.drop_column("audit_logs", "hash_registro")
    op.drop_column("audit_logs", "hash_anterior")
    op.drop_column("audit_logs", "secuencia")
