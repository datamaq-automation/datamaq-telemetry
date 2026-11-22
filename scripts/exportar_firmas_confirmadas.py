"""Exporta el catálogo de firmas confirmadas de un medidor al formato `--firmas` de datamaq-ml.

Solo lectura: no escribe en la base. Toma las cargas activas del medidor con firma `CONFIRMADA`
y escribe la lista JSON que consume `./run.sh disaggregate --firmas`.

Si el medidor no tiene firmas confirmadas, falla con código 2 y no escribe archivo: datamaq-ml
rechaza un catálogo vacío, y un `[]` escondería que nadie confirmó firmas todavía.

El archivo se escribe de forma atómica (temporal + reemplazo).

Códigos de salida: 0 ok · 1 error inesperado · 2 sin firmas confirmadas (nada escrito).
"""

import argparse
import os
import sys

# Add root directory to python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.application.mappers.json_firmas_nilm_mapper import formatear_catalogo_firmas
from src.application.use_cases.exportar_firmas_confirmadas import ExportarFirmasConfirmadasUseCase
from src.domain.cargas.exceptions import SinFirmasConfirmadasError
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_session_factory
from src.infrastructure.sqlalchemy.repositories.cargas_repository import MySQLCargasRepository

logger = get_logger("exportar_firmas_confirmadas")

CODIGO_OK = 0
CODIGO_ERROR = 1
CODIGO_SIN_FIRMAS = 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dispositivo", required=True, help="UUID de devices.id del medidor.")
    parser.add_argument("--salida", required=True, help="Ruta del JSON del catálogo a escribir.")
    args = parser.parse_args()

    db = get_session_factory()()
    try:
        resultado = ExportarFirmasConfirmadasUseCase(MySQLCargasRepository(db)).ejecutar(args.dispositivo)
    except SinFirmasConfirmadasError as e:
        logger.error("sin_firmas_confirmadas", dispositivo_id=args.dispositivo, error=str(e))
        return CODIGO_SIN_FIRMAS
    except Exception as e:
        logger.error("exportacion_firmas_fallida", dispositivo_id=args.dispositivo, error=str(e), exc_info=True)
        return CODIGO_ERROR
    finally:
        db.close()

    for load_id in resultado.sin_tolerancia_medida:
        logger.warning(
            "firma_sin_tolerancia_medida",
            dispositivo_id=args.dispositivo,
            load_id=load_id,
            detalle="sin dispersión medida; se usa la tolerancia por defecto de datamaq-ml",
        )

    temporal = f"{args.salida}.tmp"
    with open(temporal, "w", encoding="utf-8") as archivo:
        archivo.write(formatear_catalogo_firmas(resultado.firmas))
    os.replace(temporal, args.salida)

    logger.info(
        "catalogo_firmas_exportado",
        dispositivo_id=args.dispositivo,
        firmas=len(resultado.firmas),
        archivo=args.salida,
    )
    return CODIGO_OK


if __name__ == "__main__":
    raise SystemExit(main())
