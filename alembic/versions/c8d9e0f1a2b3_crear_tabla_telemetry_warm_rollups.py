"""Crea tabla telemetry_warm_rollups para capa Warm (#355).

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
Create Date: 2026-12-07 08:50:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c8d9e0f1a2b3"
down_revision: str | Sequence[str] | None = "b7c8d9e0f1a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "telemetry_warm_rollups",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=False),
        sa.Column("granularidad", sa.String(length=10), nullable=False),
        sa.Column("bucket_inicio", sa.DateTime(), nullable=False),
        sa.Column("p_avg_w", sa.Float(), nullable=False),
        sa.Column("p_max_w", sa.Float(), nullable=False),
        sa.Column("kwh_sum", sa.Float(), nullable=False),
        sa.Column("fp_avg", sa.Float(), nullable=True),
        sa.Column("muestras", sa.Integer(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_warm_dev_gran_bucket",
        "telemetry_warm_rollups",
        ["device_id", "granularidad", "bucket_inicio"],
        unique=True,
    )
    op.create_index(
        "idx_warm_dev_gran_time",
        "telemetry_warm_rollups",
        ["device_id", "granularidad", "bucket_inicio"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_warm_dev_gran_time", table_name="telemetry_warm_rollups")
    op.drop_index("uq_warm_dev_gran_bucket", table_name="telemetry_warm_rollups")
    op.drop_table("telemetry_warm_rollups")
