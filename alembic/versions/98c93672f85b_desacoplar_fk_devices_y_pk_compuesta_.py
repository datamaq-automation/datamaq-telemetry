"""desacoplar_fk_devices_y_pk_compuesta_telemetria_instantanea

Revision ID: 98c93672f85b
Revises: 7a8b9c0d1e2f
Create Date: 2026-11-15 08:33:19.768105

Desacopla la Foreign Key física de telemetry_instantaneous hacia devices.id
y reestructura la clave primaria a PRIMARY KEY (id, recorded_at) para habilitar
el particionamiento mensual por RANGE COLUMNS (Issue #240, Etapa 2).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "98c93672f85b"
down_revision: str | Sequence[str] | None = "7a8b9c0d1e2f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("telemetry_instantaneous"):
        return

    if bind.dialect.name == "mysql":
        # 1. Eliminar la Foreign Key constraint física que apunta a devices.id
        fk_names = [
            fk["name"]
            for fk in inspector.get_foreign_keys("telemetry_instantaneous")
            if fk.get("referred_table") == "devices" and fk.get("name")
        ]
        for fk_name in fk_names:
            op.drop_constraint(fk_name, "telemetry_instantaneous", type_="foreignkey")

        # 2 & 3. En MySQL InnoDB, el DROP PRIMARY KEY y ADD PRIMARY KEY deben realizarse
        # conjuntamente en la misma sentencia DDL para preservar la propiedad AUTO_INCREMENT de id.
        op.execute("ALTER TABLE telemetry_instantaneous DROP PRIMARY KEY, ADD PRIMARY KEY (id, recorded_at)")
    else:
        with op.batch_alter_table("telemetry_instantaneous") as batch_op:
            for fk in inspector.get_foreign_keys("telemetry_instantaneous"):
                if fk.get("referred_table") == "devices" and fk.get("name"):
                    batch_op.drop_constraint(fk["name"], type_="foreignkey")
            batch_op.create_primary_key("pk_telemetry_instantaneous", ["id", "recorded_at"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("telemetry_instantaneous"):
        return

    # 1. Revertir la clave primaria a (id)
    if bind.dialect.name == "mysql":
        op.execute("ALTER TABLE telemetry_instantaneous DROP PRIMARY KEY, ADD PRIMARY KEY (id)")
        # 2. Recrear la Foreign Key física hacia devices.id con ondelete="CASCADE"
        op.create_foreign_key(
            "telemetry_instantaneous_ibfk_1",
            "telemetry_instantaneous",
            "devices",
            ["device_id"],
            ["id"],
            ondelete="CASCADE",
        )
    else:
        with op.batch_alter_table("telemetry_instantaneous") as batch_op:
            batch_op.create_primary_key("pk_telemetry_instantaneous", ["id"])
            batch_op.create_foreign_key(
                "fk_telemetry_instantaneous_device_id",
                "devices",
                ["device_id"],
                ["id"],
                ondelete="CASCADE",
            )
