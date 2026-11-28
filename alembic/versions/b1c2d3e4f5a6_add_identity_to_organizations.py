"""add_identity_to_organizations (issue #326)

Revision ID: b1c2d3e4f5a6
Revises: 9a48a30d4190
Create Date: 2026-11-26 08:30:00.000000

Agrega los campos de identidad y contacto a la tabla organizations para migrar
la fuente de verdad desde GitOps (data/organizaciones.yml) hacia MySQL:
- nombre: VARCHAR(150), nullable=True
- cuit: VARCHAR(20), nullable=True, unique
- email_contacto: VARCHAR(255), nullable=True
- telefono_contacto: VARCHAR(50), nullable=True
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b1c2d3e4f5a6"
down_revision: str | Sequence[str] | None = "9a48a30d4190"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "organizations"
INDICE_CUIT = "uq_organizations_cuit"


def _tiene_columna(inspector: sa.Inspector, tabla: str, columna: str) -> bool:
    if not inspector.has_table(tabla):
        return False
    return any(c["name"] == columna for c in inspector.get_columns(tabla))


def _tiene_indice(inspector: sa.Inspector, tabla: str, indice: str) -> bool:
    if not inspector.has_table(tabla):
        return False
    return any(ix["name"] == indice for ix in inspector.get_indexes(tabla))


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLA):
        return

    if not _tiene_columna(inspector, TABLA, "nombre"):
        op.add_column(TABLA, sa.Column("nombre", sa.String(150), nullable=True))

    if not _tiene_columna(inspector, TABLA, "cuit"):
        op.add_column(TABLA, sa.Column("cuit", sa.String(20), nullable=True))

    if not _tiene_columna(inspector, TABLA, "email_contacto"):
        op.add_column(TABLA, sa.Column("email_contacto", sa.String(255), nullable=True))

    if not _tiene_columna(inspector, TABLA, "telefono_contacto"):
        op.add_column(TABLA, sa.Column("telefono_contacto", sa.String(50), nullable=True))

    # Re-inspeccionar para el índice
    inspector = sa.inspect(op.get_bind())
    if not _tiene_indice(inspector, TABLA, INDICE_CUIT):
        op.create_index(INDICE_CUIT, TABLA, ["cuit"], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLA):
        return

    if _tiene_indice(inspector, TABLA, INDICE_CUIT):
        op.drop_index(INDICE_CUIT, table_name=TABLA)

    if _tiene_columna(inspector, TABLA, "telefono_contacto"):
        op.drop_column(TABLA, "telefono_contacto")

    if _tiene_columna(inspector, TABLA, "email_contacto"):
        op.drop_column(TABLA, "email_contacto")

    if _tiene_columna(inspector, TABLA, "cuit"):
        op.drop_column(TABLA, "cuit")

    if _tiene_columna(inspector, TABLA, "nombre"):
        op.drop_column(TABLA, "nombre")
