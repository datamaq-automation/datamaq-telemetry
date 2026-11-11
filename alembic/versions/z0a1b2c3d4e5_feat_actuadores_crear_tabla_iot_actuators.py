"""feat(actuadores): crear tabla iot_actuators

Revision ID: z0a1b2c3d4e5
Revises: d2e3f4a5b6c7
Create Date: 2026-10-16 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "z0a1b2c3d4e5"
down_revision: str | Sequence[str] | None = "d2e3f4a5b6c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "iot_actuators",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("facility_id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("manufacturer", sa.String(length=50), nullable=False, server_default="GRALF"),
        sa.Column("model", sa.String(length=50), nullable=False, server_default="GF-SMBOX-PLUS"),
        sa.Column("tuya_device_id", sa.String(length=64), nullable=False),
        sa.Column("local_key", sa.String(length=64), nullable=False),
        sa.Column("ip_lan", sa.String(length=45), nullable=True),
        sa.Column("protocol_version", sa.String(length=10), nullable=False, server_default="3.4"),
        sa.Column("dp_channel", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("actuator_type", sa.String(length=30), nullable=False, server_default="SIRENA_BALIZA"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="OFF"),
        sa.Column("alert_type", sa.String(length=60), nullable=False, server_default="EXCESO_POTENCIA_CONTRATADA"),
        sa.Column("trigger_action", sa.String(length=20), nullable=False, server_default="ACTIVAR"),
        sa.Column("pulse_duration_seconds", sa.Integer(), nullable=True),
        sa.Column("auto_reset", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("unifilar_node_id", sa.String(length=36), nullable=True),
        sa.Column("last_command_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["facility_id"], ["facilities.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_actuator_facility", "iot_actuators", ["facility_id"])
    op.create_index("idx_actuator_org", "iot_actuators", ["organization_id"])
    op.create_index("idx_actuator_alert", "iot_actuators", ["facility_id", "alert_type"])
    op.create_index(op.f("ix_iot_actuators_tuya_device_id"), "iot_actuators", ["tuya_device_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_iot_actuators_tuya_device_id"), table_name="iot_actuators")
    op.drop_index("idx_actuator_alert", table_name="iot_actuators")
    op.drop_index("idx_actuator_org", table_name="iot_actuators")
    op.drop_index("idx_actuator_facility", table_name="iot_actuators")
    op.drop_table("iot_actuators")
