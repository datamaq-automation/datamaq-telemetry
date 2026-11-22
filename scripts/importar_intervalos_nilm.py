"""Importa el JSON `nilm.intervalos.v1` de datamaq-ml a `load_activity_intervals`.

Último paso del pipeline NILM (decisión 2026-11-21, repo padre). Reemplaza el día argentino
del medidor en una transacción; re-importar el mismo archivo es seguro. Los grupos con
`load_id` nulo no se insertan y se cuentan en el log (ver el caso de uso).

`--validar-solo` valida el contrato y no toca la base: útil antes de importar en producción.

Códigos de salida: 0 ok · 1 error inesperado · 2 archivo o contrato inválido / carga no
encontrada (nada se escribió).
"""

import argparse
import json
import os
import sys

# Add root directory to python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pydantic import ValidationError

from src.application.dtos.intervalos_nilm_dto import ContratoIntervalosNilmDTO
from src.application.use_cases.importar_intervalos_nilm import ImportarIntervalosNilmUseCase
from src.domain.cargas.exceptions import CargaNoEncontradaError
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_session_factory
from src.infrastructure.sqlalchemy.repositories.cargas_repository import MySQLCargasRepository
from src.infrastructure.sqlalchemy.repositories.intervalos_repository import (
    MySQLIntervalosActividadRepository,
)

logger = get_logger("importar_intervalos_nilm")


def _cantidad_intervalos(contrato: ContratoIntervalosNilmDTO) -> int:
    return sum(len(carga.intervalos) for carga in contrato.cargas)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archivo", required=True, help="JSON nilm.intervalos.v1 producido por datamaq-ml.")
    parser.add_argument("--validar-solo", action="store_true", help="Solo valida el contrato; no escribe.")
    args = parser.parse_args()

    try:
        with open(args.archivo, encoding="utf-8") as archivo:
            crudo = json.load(archivo)
        contrato = ContratoIntervalosNilmDTO.model_validate(crudo)
    except (OSError, json.JSONDecodeError) as e:
        logger.error("archivo_no_legible", archivo=args.archivo, error=str(e))
        return 2
    except ValidationError as e:
        logger.error("contrato_invalido", archivo=args.archivo, errores=e.errors(include_url=False))
        return 2

    if args.validar_solo:
        logger.info(
            "contrato_valido",
            dispositivo_id=contrato.medidor.device_id,
            fecha=contrato.fecha_local.isoformat(),
            cargas=len(contrato.cargas),
            intervalos=_cantidad_intervalos(contrato),
        )
        return 0

    db = get_session_factory()()
    try:
        resultado = ImportarIntervalosNilmUseCase(
            cargas=MySQLCargasRepository(db),
            intervalos=MySQLIntervalosActividadRepository(db),
        ).ejecutar(contrato)
    except CargaNoEncontradaError as e:
        logger.error("importacion_rechazada", error=str(e))
        return 2
    except Exception as e:
        logger.error("importacion_fallida", error=str(e), exc_info=True)
        return 1
    finally:
        db.close()

    logger.info(
        "importacion_completada",
        dispositivo_id=contrato.medidor.device_id,
        fecha=contrato.fecha_local.isoformat(),
        escritos=resultado.escritos,
        omitidos_por_correccion_humana=resultado.omitidos_por_correccion_humana,
        omitidos_sin_carga=resultado.omitidos_sin_carga,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
