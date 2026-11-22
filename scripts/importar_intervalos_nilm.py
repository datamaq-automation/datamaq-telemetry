"""Importa el JSON `nilm.intervalos.v1` de datamaq-ml a `load_activity_intervals`.

Último paso del pipeline NILM (decisión 2026-11-21, repo padre). Reemplaza el día argentino
del medidor en una transacción; re-importar el mismo archivo es seguro.

Qué se omite y se reporta (no es error):
- Grupos con `load_id` nulo: no se insertan (`omitidos_sin_carga`).
- Colisiones de ventana: dos cargas con la misma ventana exacta; se conserva la primera y se
  omite la otra (`omitidos_ventana_repetida`), con un WARNING por colisión.
- Filas corregidas a mano (`CORRECCION_HUMANA`): se preservan (`omitidos_por_correccion_humana`).

`--validar-solo` valida el contrato y no toca la base.

Códigos de salida:
- 0 importado sin omisiones de colisión.
- 4 importado, con colisiones omitidas (para que DevOps lo vea en el timer).
- 1 error inesperado.
- 2 archivo o contrato inválido, o carga no encontrada (nada se escribió).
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

CODIGO_OK = 0
CODIGO_ERROR = 1
CODIGO_ARCHIVO_INVALIDO = 2
CODIGO_IMPORTADO_CON_OMISIONES = 4


def _cantidad_intervalos(contrato: ContratoIntervalosNilmDTO) -> int:
    return sum(len(carga.intervalos) for carga in contrato.cargas)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--archivo", required=True, help="JSON nilm.intervalos.v1 producido por datamaq-ml.")
    parser.add_argument("--validar-solo", action="store_true", help="Solo valida el contrato; no escribe.")
    args = parser.parse_args()

    try:
        with open(args.archivo, encoding="utf-8") as archivo:
            crudo = json.load(archivo)
        contrato = ContratoIntervalosNilmDTO.model_validate(crudo)
    except (OSError, json.JSONDecodeError) as e:
        logger.error("archivo_no_legible", archivo=args.archivo, error=str(e))
        return CODIGO_ARCHIVO_INVALIDO
    except ValidationError as e:
        logger.error("contrato_invalido", archivo=args.archivo, errores=e.errors(include_url=False))
        return CODIGO_ARCHIVO_INVALIDO

    if args.validar_solo:
        logger.info(
            "contrato_valido",
            dispositivo_id=contrato.medidor.device_id,
            fecha=contrato.fecha_local.isoformat(),
            cargas=len(contrato.cargas),
            intervalos=_cantidad_intervalos(contrato),
        )
        return CODIGO_OK

    db = get_session_factory()()
    try:
        resultado = ImportarIntervalosNilmUseCase(
            cargas=MySQLCargasRepository(db),
            intervalos=MySQLIntervalosActividadRepository(db),
        ).ejecutar(contrato)
    except CargaNoEncontradaError as e:
        logger.error("importacion_rechazada", error=str(e))
        return CODIGO_ARCHIVO_INVALIDO
    except Exception as e:
        logger.error("importacion_fallida", error=str(e), exc_info=True)
        return CODIGO_ERROR
    finally:
        db.close()

    for colision in resultado.colisiones:
        logger.warning(
            "ventana_repetida_omitida",
            dispositivo_id=contrato.medidor.device_id,
            inicio_utc=colision.inicio_utc.isoformat(),
            fin_utc=colision.fin_utc.isoformat(),
            carga_conservada_id=colision.carga_conservada_id,
            carga_omitida_id=colision.carga_omitida_id,
        )

    logger.info(
        "importacion_completada",
        dispositivo_id=contrato.medidor.device_id,
        fecha=contrato.fecha_local.isoformat(),
        escritos=resultado.escritos,
        omitidos_por_correccion_humana=resultado.omitidos_por_correccion_humana,
        omitidos_sin_carga=resultado.omitidos_sin_carga,
        omitidos_ventana_repetida=resultado.omitidos_ventana_repetida,
    )
    if resultado.omitidos_ventana_repetida:
        return CODIGO_IMPORTADO_CON_OMISIONES
    return CODIGO_OK


if __name__ == "__main__":
    raise SystemExit(main())
