"""loads: columnas nulas para contactores del Automate 24V-4M (issue #289)

Revision ID: 7c1d2e3f4a5b
Revises: a3a238b66d91
Create Date: 2026-11-22 10:00:00.000000

Agrega a `loads` los datos que ubican una carga en la planta y la conectan a una entrada
del autómata: el nodo de alimentación (trafo o tablero del unifilar), el equipo Automate y
el canal digital (P1 a P12). También el tipo de proceso y la forma de arranque, que cambian
la firma de potencia.

Todas las columnas son nulas: las cargas existentes no cambian. El UNIQUE
`(automate_device_id, canal_entrada)` admite varias filas con NULL en MySQL y SQLite, así que
no afecta a las cargas sin autómata. No toca `load_activity_intervals` ni la unicidad de
intervalos.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7c1d2e3f4a5b"
down_revision: str | Sequence[str] | None = "a3a238b66d91"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLA = "loads"
COLUMNAS_NUEVAS = ("nodo_alimentacion_id", "automate_device_id", "canal_entrada", "tipo_proceso", "forma_arranque")
UNICO_CANAL = "uq_loads_automate_canal"
FK_NODO = "fk_loads_nodo_alimentacion"
FK_AUTOMATE = "fk_loads_automate_device"


def _columnas_existentes(inspector: sa.Inspector) -> set[str]:
    return {c["name"] for c in inspector.get_columns(TABLA)}


def _fks_existentes(inspector: sa.Inspector) -> set[str]:
    return {nombre for fk in inspector.get_foreign_keys(TABLA) if (nombre := fk.get("name")) is not None}


def _unicos_existentes(inspector: sa.Inspector) -> set[str]:
    return {nombre for uq in inspector.get_unique_constraints(TABLA) if (nombre := uq.get("name")) is not None}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(TABLA):
        return

    faltantes = [c for c in COLUMNAS_NUEVAS if c not in _columnas_existentes(inspector)]
    if faltantes:
        with op.batch_alter_table(TABLA) as batch:
            if "nodo_alimentacion_id" in faltantes:
                batch.add_column(sa.Column("nodo_alimentacion_id", sa.String(36), nullable=True))
            if "automate_device_id" in faltantes:
                batch.add_column(sa.Column("automate_device_id", sa.String(36), nullable=True))
            if "canal_entrada" in faltantes:
                batch.add_column(sa.Column("canal_entrada", sa.SmallInteger(), nullable=True))
            if "tipo_proceso" in faltantes:
                batch.add_column(sa.Column("tipo_proceso", sa.String(20), nullable=True))
            if "forma_arranque" in faltantes:
                batch.add_column(sa.Column("forma_arranque", sa.String(30), nullable=True))

    # Claves foráneas: solo en MySQL. SQLite no admite ALTER ... ADD CONSTRAINT, y el modo batch no resuelve
    # una FK hacia una tabla que no está en el metadata del batch. El único sí se crea, como índice (#387).
    if bind.dialect.name != "mysql":
        op.create_index(UNICO_CANAL, TABLA, ["automate_device_id", "canal_entrada"], unique=True, if_not_exists=True)
        return
    inspector = sa.inspect(bind)
    fks = _fks_existentes(inspector)
    if inspector.has_table("unifilar_nodes") and FK_NODO not in fks:
        op.create_foreign_key(FK_NODO, TABLA, "unifilar_nodes", ["nodo_alimentacion_id"], ["id"], ondelete="SET NULL")
    if inspector.has_table("devices") and FK_AUTOMATE not in fks:
        op.create_foreign_key(FK_AUTOMATE, TABLA, "devices", ["automate_device_id"], ["id"], ondelete="SET NULL")
    if UNICO_CANAL not in _unicos_existentes(inspector):
        op.create_unique_constraint(UNICO_CANAL, TABLA, ["automate_device_id", "canal_entrada"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(TABLA):
        return

    if bind.dialect.name == "mysql":
        if FK_AUTOMATE in _fks_existentes(inspector):
            op.drop_constraint(FK_AUTOMATE, TABLA, type_="foreignkey")
        if FK_NODO in _fks_existentes(inspector):
            op.drop_constraint(FK_NODO, TABLA, type_="foreignkey")
        # Después de las claves foráneas: MySQL no permite borrar el índice del que dependen (#387).
        if UNICO_CANAL in _unicos_existentes(inspector):
            op.drop_constraint(UNICO_CANAL, TABLA, type_="unique")
    else:
        op.drop_index(UNICO_CANAL, table_name=TABLA, if_exists=True)

    inspector = sa.inspect(bind)
    # DROP COLUMN directo: en SQLite (>= 3.35) y MySQL, las columnas nuevas ya no tienen FK ni UNIQUE
    # en este punto. El batch reflejaría la FK a `devices` y fallaría en bases legacy.
    for columna in [c for c in COLUMNAS_NUEVAS if c in _columnas_existentes(inspector)]:
        op.drop_column(TABLA, columna)
