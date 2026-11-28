"""expansion_topologia_unifilar_y_devices (issue #416)

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
Create Date: 2026-11-27 09:30:00.000000

Migración de expansión para paridad formal entre YAML y MySQL:
- devices: agrega columna nullable tension_nominal_v
- activos_unifilar: agrega ACOMETIDA al enum tipo_activo_unifilar
- activos_unifilar: agrega columnas nullable para campos de contrato y metadatos:
    potencia_contratada_punta_kw, potencia_contratada_fuera_punta_kw,
    capacidad_convenida_kw, esquema_potencia, categoria_tarifaria,
    distribuidora, penalizacion_reactiva_aplica, interruptor_cabecera,
    metadatos_placa, fuente_dato, notas_metrologicas, orientacion, es_pasante
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d3e4f5a6b7c8"
down_revision: str | Sequence[str] | None = "c2d3e4f5a6b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA_DEVICES = "devices"
TABLA_ACTIVOS = "activos_unifilar"

VALORES_ENUM_VIEJO = (
    "TRANSFORMADOR",
    "TGBT",
    "TABLERO_SECCIONAL",
    "LINEA",
    "MAQUINA",
    "CARGA_VIRTUAL",
)

VALORES_ENUM_NUEVO = (
    "ACOMETIDA",
    "TRANSFORMADOR",
    "TGBT",
    "TABLERO_SECCIONAL",
    "LINEA",
    "MAQUINA",
    "CARGA_VIRTUAL",
)


def _tiene_columna(inspector: sa.Inspector, tabla: str, columna: str) -> bool:
    if not inspector.has_table(tabla):
        return False
    return any(c["name"] == columna for c in inspector.get_columns(tabla))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_mysql = bind.dialect.name == "mysql"

    # 1. Expandir devices
    if inspector.has_table(TABLA_DEVICES):
        if not _tiene_columna(inspector, TABLA_DEVICES, "tension_nominal_v"):
            op.add_column(TABLA_DEVICES, sa.Column("tension_nominal_v", sa.Float(), nullable=True))

    # 2. Expandir activos_unifilar
    if inspector.has_table(TABLA_ACTIVOS):
        if is_mysql:
            # En MySQL expandimos el tipo enum
            op.execute(
                f"ALTER TABLE {TABLA_ACTIVOS} MODIFY COLUMN tipo "
                f"ENUM({', '.join(repr(v) for v in VALORES_ENUM_NUEVO)}) NOT NULL"
            )

        columnas_a_agregar = [
            ("potencia_contratada_punta_kw", sa.Float(), True, None),
            ("potencia_contratada_fuera_punta_kw", sa.Float(), True, None),
            ("capacidad_convenida_kw", sa.Float(), True, None),
            ("esquema_potencia", sa.String(64), True, None),
            ("categoria_tarifaria", sa.String(32), True, None),
            ("distribuidora", sa.String(32), True, None),
            ("penalizacion_reactiva_aplica", sa.Boolean(), True, None),
            ("interruptor_cabecera", sa.JSON(), True, None),
            ("metadatos_placa", sa.JSON(), True, None),
            ("fuente_dato", sa.String(64), True, None),
            ("notas_metrologicas", sa.Text(), True, None),
            ("orientacion", sa.String(32), True, None),
            ("es_pasante", sa.Boolean(), False, sa.text("0")),
        ]

        for nombre_col, tipo_col, nullable_col, server_default in columnas_a_agregar:
            if not _tiene_columna(inspector, TABLA_ACTIVOS, nombre_col):
                if server_default is not None:
                    op.add_column(
                        TABLA_ACTIVOS,
                        sa.Column(nombre_col, tipo_col, nullable=nullable_col, server_default=server_default),
                    )
                else:
                    op.add_column(
                        TABLA_ACTIVOS,
                        sa.Column(nombre_col, tipo_col, nullable=nullable_col),
                    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_mysql = bind.dialect.name == "mysql"

    if inspector.has_table(TABLA_ACTIVOS):
        for col in (
            "potencia_contratada_punta_kw",
            "potencia_contratada_fuera_punta_kw",
            "capacidad_convenida_kw",
            "esquema_potencia",
            "categoria_tarifaria",
            "distribuidora",
            "penalizacion_reactiva_aplica",
            "interruptor_cabecera",
            "metadatos_placa",
            "fuente_dato",
            "notas_metrologicas",
            "orientacion",
            "es_pasante",
        ):
            if _tiene_columna(inspector, TABLA_ACTIVOS, col):
                op.drop_column(TABLA_ACTIVOS, col)

        if is_mysql:
            op.execute(
                f"ALTER TABLE {TABLA_ACTIVOS} MODIFY COLUMN tipo "
                f"ENUM({', '.join(repr(v) for v in VALORES_ENUM_VIEJO)}) NOT NULL"
            )

    if inspector.has_table(TABLA_DEVICES):
        if _tiene_columna(inspector, TABLA_DEVICES, "tension_nominal_v"):
            op.drop_column(TABLA_DEVICES, "tension_nominal_v")
