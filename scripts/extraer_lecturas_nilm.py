"""Extrae un día de lecturas de un medidor (P, Q y energía acumulada) a CSV para datamaq-ml.

Primer paso del pipeline NILM de la decisión 2026-11-21 (repo padre): esto extrae, datamaq-ml
desagrega, y `scripts/importar_intervalos_nilm.py` vuelve a telemetry. Lee solo lecturas
confiables (`es_dato_confiable`) y del día argentino `[D 03:00Z, D+1 03:00Z)`.

Salida: `--salida-dir DIR` escribe `DIR/<device-id>_<AAAA-MM-DD>.csv`, el nombre que espera
datamaq-ml. `--salida ARCHIVO` escribe en la ruta indicada.

Falla con código 2 si el día supera `--max-filas`, sin escribir archivo: nunca entrega un
día truncado. El archivo se escribe de forma atómica (temporal + reemplazo).
"""

import argparse
import os
import sys
from datetime import date

# Add root directory to python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.application.mappers.csv_lecturas_nilm_mapper import (
    formatear_csv_lecturas_nilm,
    nombre_archivo_mediciones,
)
from src.application.use_cases.extraer_lecturas_nilm import (
    MAX_FILAS_POR_DIA,
    ExtraerLecturasDiaUseCase,
)
from src.domain.cargas.exceptions import LecturasExcedenLimiteError
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_session_factory
from src.infrastructure.sqlalchemy.repositories.cargas_repository import (
    MySQLEnergiaAcumuladaRepository,
    MySQLSeriePotenciaRepository,
)

logger = get_logger("extraer_lecturas_nilm")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dispositivo", required=True, help="UUID de devices.id del medidor.")
    parser.add_argument("--fecha", required=True, type=date.fromisoformat, help="Día argentino, YYYY-MM-DD.")
    destino = parser.add_mutually_exclusive_group(required=True)
    destino.add_argument("--salida", help="Ruta exacta del CSV a escribir.")
    destino.add_argument("--salida-dir", help="Directorio; el archivo se nombra <device-id>_<fecha>.csv.")
    parser.add_argument("--max-filas", type=int, default=MAX_FILAS_POR_DIA, help="Tope de filas del día.")
    args = parser.parse_args()

    ruta = args.salida or os.path.join(args.salida_dir, nombre_archivo_mediciones(args.dispositivo, args.fecha))

    db = get_session_factory()()
    try:
        use_case = ExtraerLecturasDiaUseCase(
            serie=MySQLSeriePotenciaRepository(db),
            energia=MySQLEnergiaAcumuladaRepository(db),
            max_filas=args.max_filas,
        )
        filas = use_case.ejecutar(args.dispositivo, args.fecha)
    except LecturasExcedenLimiteError as e:
        logger.error("extraccion_truncada_rechazada", error=str(e))
        return 2
    except Exception as e:
        logger.error("extraccion_fallida", error=str(e), exc_info=True)
        return 1
    finally:
        db.close()

    temporal = f"{ruta}.tmp"
    with open(temporal, "w", encoding="utf-8") as archivo:
        for linea in formatear_csv_lecturas_nilm(filas):
            archivo.write(linea)
    os.replace(temporal, ruta)

    logger.info(
        "extraccion_completada",
        dispositivo_id=args.dispositivo,
        fecha=args.fecha.isoformat(),
        filas=len(filas),
        archivo=ruta,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
