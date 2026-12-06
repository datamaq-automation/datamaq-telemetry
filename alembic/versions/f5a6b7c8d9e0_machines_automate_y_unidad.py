"""machines: Automate que cuenta la producción y unidad contada (issue #547)

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-12-05 23:00:00.000000

`machines.device_id` es el medidor (marcha y parada). La producción la cuenta el Automate.

Aditiva: dos columnas nulables, sin datos que migrar. Riesgo bajo.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f5a6b7c8d9e0"
down_revision: str | Sequence[str] | None = "e4f5a6b7c8d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "machines"
FK = "fk_machines_automate_device"
UNICO = "uq_machines_automate_device"
# SQLite recrea la tabla: sin esto el reflejo exige que existan las tablas referidas (bases legacy de test).
SIN_RESOLVER_FK = {"resolve_fks": False}


def _columnas() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLA)}


def upgrade() -> None:
    if "automate_device_id" in _columnas():
        return
    with op.batch_alter_table(TABLA, reflect_kwargs=SIN_RESOLVER_FK) as batch:
        batch.add_column(sa.Column("automate_device_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("production_unit", sa.String(20), nullable=True))
        batch.create_unique_constraint(UNICO, ["automate_device_id"])
        batch.create_foreign_key(FK, "devices", ["automate_device_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    if "automate_device_id" not in _columnas():
        return
    # La clave foránea primero: MySQL no deja quitar el índice único que la sostiene.
    with op.batch_alter_table(TABLA, reflect_kwargs=SIN_RESOLVER_FK) as batch:
        batch.drop_constraint(FK, type_="foreignkey")
        batch.drop_constraint(UNICO, type_="unique")
        batch.drop_column("automate_device_id")
        batch.drop_column("production_unit")
