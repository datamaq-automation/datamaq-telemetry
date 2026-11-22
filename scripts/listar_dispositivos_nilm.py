"""Lista los dispositivos que entran al pipeline NILM: uno por línea, a stdout.

Un dispositivo entra si tiene al menos una carga activa con firma `CONFIRMADA`. Solo lectura.
Sin dispositivos imprime nada y sale con 0: que la lista esté vacía lo decide el pipeline
(`scripts/nilm_diario.sh` falla con un mensaje claro en ese caso).

Códigos de salida: 0 ok (puede ser una lista vacía) · 1 error al consultar la base.
"""

import argparse
import os
import sys

# Add root directory to python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.application.use_cases.listar_dispositivos_nilm import ListarDispositivosNilmUseCase
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_session_factory
from src.infrastructure.sqlalchemy.repositories.cargas_repository import MySQLCargasRepository

logger = get_logger("listar_dispositivos_nilm")

CODIGO_OK = 0
CODIGO_ERROR = 1


def main() -> int:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()

    db = get_session_factory()()
    try:
        dispositivos = ListarDispositivosNilmUseCase(MySQLCargasRepository(db)).ejecutar()
    except Exception as e:
        logger.error("listado_dispositivos_fallido", error=str(e), exc_info=True)
        return CODIGO_ERROR
    finally:
        db.close()

    for dispositivo_id in dispositivos:
        print(dispositivo_id)
    return CODIGO_OK


if __name__ == "__main__":
    raise SystemExit(main())
