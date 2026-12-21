"""Cambia la FK de auditoria_cambios_ti.device_id a RESTRICT (#269).

Revision ID: f2a3b4c5d6e7
Revises: 9a8b7c6d5e4f
Create Date: 2026-12-20 19:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2a3b4c5d6e7"
down_revision: str | Sequence[str] | None = "9a8b7c6d5e4f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}
_FK_NAME = "fk_auditoria_cambios_ti_device_id_devices"


def _cambiar_ondelete_fk(ondelete: str) -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("auditoria_cambios_ti") or not inspector.has_table("devices"):
        return
    fks = [
        fk
        for fk in inspector.get_foreign_keys("auditoria_cambios_ti")
        if fk.get("referred_table") == "devices" and fk.get("constrained_columns") == ["device_id"]
    ]
    with op.batch_alter_table("auditoria_cambios_ti", naming_convention=_NAMING_CONVENTION) as batch_op:
        for fk in fks:
            nombre = fk.get("name") or _FK_NAME
            batch_op.drop_constraint(nombre, type_="foreignkey")
        batch_op.create_foreign_key(
            _FK_NAME,
            "devices",
            ["device_id"],
            ["id"],
            ondelete=ondelete,
        )


def upgrade() -> None:
    _cambiar_ondelete_fk("RESTRICT")


def downgrade() -> None:
    _cambiar_ondelete_fk("CASCADE")
