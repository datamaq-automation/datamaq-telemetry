"""Agrega índice cubriente idx_telemetry_inst_covering_power en telemetry_instantaneous (#356).

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-12-07 09:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d9e0f1a2b3c4"
down_revision: str | Sequence[str] | None = "c8d9e0f1a2b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDICE = "idx_telemetry_inst_covering_power"
_TABLA = "telemetry_instantaneous"


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    indices = {idx["name"] for idx in insp.get_indexes(_TABLA)}
    if _INDICE in indices:
        return
    cols = {c["name"] for c in insp.get_columns(_TABLA)}
    if {"device_id", "recorded_at", "total_active_power", "total_power_factor"}.issubset(cols):
        op.create_index(
            _INDICE,
            _TABLA,
            ["device_id", "recorded_at", "total_active_power", "total_power_factor"],
            unique=False,
        )


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    indices = {idx["name"] for idx in insp.get_indexes(_TABLA)}
    if _INDICE in indices:
        op.drop_index(_INDICE, table_name=_TABLA)
