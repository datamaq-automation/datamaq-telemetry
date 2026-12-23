"""tests/unit/test_esquema_sqlite_migrado.py — El SQLite de test es el de las migraciones (#387)."""

from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from src.infrastructure.sqlalchemy import (  # noqa: F401 - registran sus tablas en Base.metadata
    models_asistencia,
    models_asistente,
    models_cargas,
    models_consumo_mqtt,
    models_facturas,
    models_parametros_regulatorios,
    models_tokens_mcp,
    oauth_models,
)
from src.infrastructure.sqlalchemy.models import Base
from tests.helpers.esquema import crear_esquema

# Diferencias conocidas, propias de SQLite (en MySQL la comparación no da ninguna): (operación, tabla).
DIFERENCIAS_CONOCIDAS = {
    ("add_fk", "loads"),  # SQLite no admite agregar la clave foránea de automate_device_id
    ("add_constraint", "loads"),  # el único existe como índice
    ("remove_index", "loads"),
    ("add_constraint", "organizations"),  # ídem con el CUIT
    ("remove_index", "organizations"),
    ("remove_fk", "telemetry_instantaneous"),  # MySQL la quita al particionar; SQLite no particiona
}


def _resumen(diferencia) -> tuple[str, str]:
    if isinstance(diferencia, list):
        diferencia = diferencia[0]
        return diferencia[0], diferencia[2]
    objeto = diferencia[1]
    return diferencia[0], getattr(objeto, "table", objeto).name


def test_el_sqlite_de_test_coincide_con_el_orm_salvo_lo_conocido():
    engine = create_engine("sqlite://")
    crear_esquema(engine)

    with engine.connect() as conn:
        diferencias = {_resumen(d) for d in compare_metadata(MigrationContext.configure(conn), Base.metadata)}

    assert diferencias <= DIFERENCIAS_CONOCIDAS, diferencias - DIFERENCIAS_CONOCIDAS
    assert "alembic_version" in inspect(engine).get_table_names()
