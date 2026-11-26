"""add_facility_zones_and_device_layouts (issue #326)

Revision ID: c2d3e4f5a6b7
Revises: b1c2d3e4f5a6
Create Date: 2026-11-26 09:10:00.000000

Crea tablas normalizadas para zonas espaciales y posicionamiento de layout en plantas:
- facility_zones (id, facility_id, nombre, posicion_x, posicion_y, ancho, alto, created_at, updated_at)
- facility_device_layouts (id, facility_id, device_id, zona_id, posicion_x, posicion_y, created_at, updated_at)
- Agrega índice jerárquico optimizado idx_activos_unifilar_planta_parent en activos_unifilar
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c2d3e4f5a6b7"
down_revision: str | Sequence[str] | None = "b1c2d3e4f5a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA_ZONAS = "facility_zones"
TABLA_LAYOUTS = "facility_device_layouts"
TABLA_ACTIVOS = "activos_unifilar"
TABLA_DEVICES = "devices"
INDICE_ACTIVOS_PARENT = "idx_activos_unifilar_planta_parent"
COLUMNA_ENERGIA_CORREGIDA = "energia_desde_potencia_corregida"


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())

    # 1. Crear tabla facility_zones si no existe
    if not inspector.has_table(TABLA_ZONAS):
        op.create_table(
            TABLA_ZONAS,
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column(
                "facility_id",
                sa.String(36),
                sa.ForeignKey("facilities.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("nombre", sa.String(150), nullable=False),
            sa.Column("posicion_x", sa.Float(), nullable=False),
            sa.Column("posicion_y", sa.Float(), nullable=False),
            sa.Column("ancho", sa.Float(), nullable=False),
            sa.Column("alto", sa.Float(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_facility_zones_facility_id",
            TABLA_ZONAS,
            ["facility_id"],
        )

    # 2. Crear tabla facility_device_layouts si no existe
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLA_LAYOUTS):
        op.create_table(
            TABLA_LAYOUTS,
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column(
                "facility_id",
                sa.String(36),
                sa.ForeignKey("facilities.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "device_id",
                sa.String(36),
                sa.ForeignKey("devices.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "zona_id",
                sa.String(64),
                sa.ForeignKey("facility_zones.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("posicion_x", sa.Float(), nullable=False),
            sa.Column("posicion_y", sa.Float(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("facility_id", "device_id", name="uq_facility_device_layouts_facility_device"),
        )
        op.create_index(
            "ix_facility_device_layouts_facility_id",
            TABLA_LAYOUTS,
            ["facility_id"],
        )
        op.create_index(
            "ix_facility_device_layouts_device_id",
            TABLA_LAYOUTS,
            ["device_id"],
        )
        op.create_index(
            "ix_facility_device_layouts_zona_id",
            TABLA_LAYOUTS,
            ["zona_id"],
        )

    # 3. Optimizar índices en activos_unifilar para árbol jerárquico
    if inspector.has_table(TABLA_ACTIVOS):
        indices_existentes = [ix["name"] for ix in inspector.get_indexes(TABLA_ACTIVOS)]
        if INDICE_ACTIVOS_PARENT not in indices_existentes:
            op.create_index(
                INDICE_ACTIVOS_PARENT,
                TABLA_ACTIVOS,
                ["planta_id", "parent_id"],
            )

    # 4. Agregar energia_desde_potencia_corregida en devices (#93 / #324)
    if inspector.has_table(TABLA_DEVICES):
        cols_devices = [c["name"] for c in inspector.get_columns(TABLA_DEVICES)]
        if COLUMNA_ENERGIA_CORREGIDA not in cols_devices:
            op.add_column(
                TABLA_DEVICES,
                sa.Column(COLUMNA_ENERGIA_CORREGIDA, sa.Boolean(), server_default="0", nullable=False),
            )


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())

    if inspector.has_table(TABLA_DEVICES):
        cols_devices = [c["name"] for c in inspector.get_columns(TABLA_DEVICES)]
        if COLUMNA_ENERGIA_CORREGIDA in cols_devices:
            op.drop_column(TABLA_DEVICES, COLUMNA_ENERGIA_CORREGIDA)

    if inspector.has_table(TABLA_ACTIVOS):
        indices = [ix["name"] for ix in inspector.get_indexes(TABLA_ACTIVOS)]
        if INDICE_ACTIVOS_PARENT in indices:
            op.drop_index(INDICE_ACTIVOS_PARENT, table_name=TABLA_ACTIVOS)

    if inspector.has_table(TABLA_LAYOUTS):
        op.drop_table(TABLA_LAYOUTS)

    if inspector.has_table(TABLA_ZONAS):
        op.drop_table(TABLA_ZONAS)
