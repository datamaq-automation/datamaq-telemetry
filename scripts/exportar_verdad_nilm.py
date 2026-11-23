"""scripts/exportar_verdad_nilm.py — Exportación CLI de verdad de terreno nilm.verdad.v1 (issue #292).

Escribe `<device_id>_<fecha>.verdad.json` con:
- Permisos 0600 en archivo y 0700 en directorio de salida.
- Rechazo si la salida está dentro de la raíz del repositorio.
- Escritura atómica (archivo temporal + os.replace).
- Logs estructurados con sólo conteos/métricas agregadas (sin instantes ni valores individuales).
"""

import argparse
import os
import sys
from datetime import date
from pathlib import Path

# Add root directory to python path
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from src.application.use_cases.exportar_verdad_nilm import ExportarVerdadNilmUseCase  # noqa: E402
from src.infrastructure.settings.logger import get_logger  # noqa: E402
from src.infrastructure.sqlalchemy.database import get_session_factory  # noqa: E402
from src.infrastructure.sqlalchemy.repositories.cargas_repository import MySQLCargasRepository  # noqa: E402
from src.infrastructure.sqlalchemy.repositories.dispositivos_repository import MySQLDispositivosRepository  # noqa: E402
from src.infrastructure.sqlalchemy.repositories.estados_entrada_automate_repository import (  # noqa: E402
    MySQLEstadosEntradaAutomateRepository,
)
from src.infrastructure.sqlalchemy.repositories.transiciones_conectividad_repository import (  # noqa: E402
    MySQLTransicionesConectividadRepository,
)

logger = get_logger("exportar_verdad_nilm")


def validar_directorio_salida(dir_path: Path) -> None:
    dir_res = dir_path.resolve()
    # Rechazo si está dentro del repositorio
    if dir_res == RAIZ or dir_res.is_relative_to(RAIZ):
        raise ValueError(f"Por seguridad la salida no puede estar dentro del repositorio: {dir_res}")

    if not dir_res.exists():
        dir_res.mkdir(parents=True, mode=0o700)
    else:
        # Asegurar permisos 0700
        os.chmod(dir_res, 0o700)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dispositivo", required=True, help="UUID de devices.id del autómata.")
    parser.add_argument("--fecha", required=True, type=date.fromisoformat, help="Día argentino, YYYY-MM-DD.")
    parser.add_argument("--salida-dir", required=True, help="Directorio de destino (fuera del repo).")
    args = parser.parse_args()

    dir_salida = Path(args.salida_dir)
    try:
        validar_directorio_salida(dir_salida)
    except Exception as e:
        logger.error("error_validacion_directorio_salida", error=str(e))
        return 1

    nombre_archivo = f"{args.dispositivo}_{args.fecha.isoformat()}.verdad.json"
    ruta_final = dir_salida.resolve() / nombre_archivo
    ruta_tmp = dir_salida.resolve() / f"{nombre_archivo}.tmp"

    db = get_session_factory()()
    try:
        use_case = ExportarVerdadNilmUseCase(
            repo_dispositivos=MySQLDispositivosRepository(db),
            repo_cargas=MySQLCargasRepository(db),
            repo_estados=MySQLEstadosEntradaAutomateRepository(db),
            repo_conectividad=MySQLTransicionesConectividadRepository(db),
        )
        dto, metricas = use_case.ejecutar(args.dispositivo, args.fecha)
    except Exception as e:
        logger.error("exportacion_verdad_fallida", error=str(e), exc_info=True)
        return 1
    finally:
        db.close()

    try:
        # Escritura atómica con permisos 0600
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        mode = 0o600
        fd = os.open(str(ruta_tmp), flags, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(dto.model_dump_json(indent=2))
        os.replace(ruta_tmp, ruta_final)
    except Exception as e:
        if ruta_tmp.exists():
            ruta_tmp.unlink(missing_ok=True)
        logger.error("escritura_verdad_fallida", error=str(e), exc_info=True)
        return 1

    logger.info(
        "exportacion_verdad_completada",
        dispositivo_id=args.dispositivo,
        fecha=args.fecha.isoformat(),
        cargas=metricas.total_cargas,
        intervalos=metricas.total_intervalos,
        estado_calidad=metricas.estado_calidad,
        archivo=str(ruta_final),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
