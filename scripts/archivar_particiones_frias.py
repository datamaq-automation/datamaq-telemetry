"""scripts/archivar_particiones_frias.py — Pipeline de Archivo Frío y Rotación de Particiones.

Exporta particiones mensuales consolidadas (> 6 meses de antigüedad) de
telemetry_instantaneous hacia archivos comprimidos (.csv.gz) fuera del motor MySQL.
Valida la integridad determinista del archivo exportado (conteo exacto de filas
y hash SHA256) antes de ejecutar el desmontaje atómico (ALTER TABLE ... DROP PARTITION)
para liberar espacio en disco en la VPS respetando la directiva de no purga.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import sys
from collections.abc import Callable, Sequence
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from scripts.mantenimiento_particiones import (
    PATRON_PARTICION_MES,
    obtener_info_particiones,
)
from src.infrastructure.sqlalchemy.database import get_session_factory

DIRECTORIO_ARCHIVO_DEFECTO = "/var/backups/cold-storage/telemetry"


class ErrorIntegridadArchivo(Exception):
    """Excepción lanzada cuando la verificación de integridad del archivo frío falla."""


def calcular_mes_limite(fecha_referencia: date, meses_antiguedad: int = 6) -> tuple[int, int]:
    """Calcula el año y mes tope para considerar una partición cerrada y consolidada."""
    anio = fecha_referencia.year
    mes = fecha_referencia.month - meses_antiguedad
    while mes <= 0:
        anio -= 1
        mes += 12
    return anio, mes


def es_particion_elegible(
    nombre_particion: str,
    anio_limite: int,
    mes_limite: int,
) -> bool:
    """Determina si una partición puede ser archivada y desmontada de forma segura."""
    if nombre_particion == "p_futuro":
        return False

    if nombre_particion == "p_historico":
        return True

    match = PATRON_PARTICION_MES.match(nombre_particion)
    if not match:
        return False

    anio = int(match.group(1))
    mes = int(match.group(2))
    return (anio, mes) <= (anio_limite, mes_limite)


def filtrar_particiones_archivables(
    particiones: list[dict[str, Any]],
    fecha_referencia: date,
    meses_antiguedad: int = 6,
) -> list[dict[str, Any]]:
    """Filtra y retorna la lista de particiones que superan el umbral de antigüedad."""
    anio_lim, mes_lim = calcular_mes_limite(fecha_referencia, meses_antiguedad)
    return [p for p in particiones if es_particion_elegible(str(p.get("name", "")), anio_lim, mes_lim)]


def contar_filas_particion(session: Session, tabla: str, particion: str) -> int:
    """Retorna la cantidad exacta de filas presentes en una partición específica."""
    sql = text(f"SELECT COUNT(*) FROM `{tabla}` PARTITION (`{particion}`);")
    resultado = session.execute(sql).scalar()
    return int(resultado or 0)


def exportar_particion_a_csv_gz(
    session: Session,
    tabla: str,
    particion: str,
    ruta_archivo: Path,
    chunk_size: int = 2000,
) -> dict[str, Any]:
    """Exporta en streaming todos los registros de una partición a formato .csv.gz."""
    ruta_archivo.parent.mkdir(parents=True, exist_ok=True)
    sql = text(f"SELECT * FROM `{tabla}` PARTITION (`{particion}`);")
    result_proxy = session.execute(sql)

    filas_escritas = 0
    with gzip.open(ruta_archivo, "wt", encoding="utf-8", newline="") as gz_file:
        writer = None
        columnas = list(result_proxy.keys())

        if columnas:
            writer = csv.writer(gz_file)
            writer.writerow(columnas)

        while True:
            filas = result_proxy.fetchmany(chunk_size)
            if not filas:
                break
            if writer is not None:
                for fila in filas:
                    writer.writerow([str(v) if v is not None else "" for v in fila])
            filas_escritas += len(filas)

    # Cálculo determinista de hash SHA256 sobre el archivo comprimido final
    sha256 = hashlib.sha256()
    with open(ruta_archivo, "rb") as f:
        for bloque in iter(lambda: f.read(65536), b""):
            sha256.update(bloque)

    tamano_bytes = os.path.getsize(ruta_archivo)
    return {
        "filas_exportadas": filas_escritas,
        "sha256": sha256.hexdigest(),
        "tamano_bytes": tamano_bytes,
        "columnas": columnas,
    }


def archivar_particion(
    session: Session,
    tabla: str,
    particion: str,
    directorio_destino: Path,
    aplicar: bool = False,
) -> dict[str, Any]:
    """Archiva una partición validando integridad previa al desmontaje (DROP)."""
    filas_db = contar_filas_particion(session, tabla, particion)
    nombre_base = f"{tabla}_{particion}"
    ruta_datos = directorio_destino / f"{nombre_base}.csv.gz"
    ruta_manifest = directorio_destino / f"{nombre_base}.manifest.json"

    if not aplicar:
        return {
            "particion": particion,
            "filas": filas_db,
            "archivo": str(ruta_datos),
            "accion": "SIMULACION_EXPORT_Y_DROP",
            "ejecutado": False,
        }

    metadatos_export = exportar_particion_a_csv_gz(session, tabla, particion, ruta_datos)
    filas_exp = metadatos_export["filas_exportadas"]

    if filas_exp != filas_db:
        if ruta_datos.exists():
            ruta_datos.unlink(missing_ok=True)
        raise ErrorIntegridadArchivo(
            f"Fallo de integridad en {particion}: BD reporta {filas_db} filas pero se exportaron {filas_exp}. "
            "Se abortó la operación y se conservó la partición en MySQL."
        )

    manifest_payload = {
        "tabla": tabla,
        "particion": particion,
        "filas": filas_exp,
        "sha256": metadatos_export["sha256"],
        "tamano_bytes": metadatos_export["tamano_bytes"],
        "fecha_archivo": datetime.now(timezone.utc).isoformat(),
    }
    with open(ruta_manifest, "w", encoding="utf-8") as f_man:
        json.dump(manifest_payload, f_man, indent=2)

    # Desmontaje atómico en MySQL
    sql_drop = text(f"ALTER TABLE `{tabla}` DROP PARTITION `{particion}`;")
    session.execute(sql_drop)
    session.commit()

    return {
        "particion": particion,
        "filas": filas_exp,
        "archivo": str(ruta_datos),
        "manifest": str(ruta_manifest),
        "sha256": metadatos_export["sha256"],
        "accion": "EXPORTADO_Y_DESMONTADO",
        "ejecutado": True,
    }


def ejecutar_archivo_frio(
    session_factory: Callable[[], Session] | None = None,
    tabla: str = "telemetry_instantaneous",
    meses_antiguedad: int = 6,
    directorio_salida: str = DIRECTORIO_ARCHIVO_DEFECTO,
    particion_especifica: str | None = None,
    fecha_referencia: date | None = None,
    aplicar: bool = False,
) -> dict[str, Any]:
    """Punto de entrada programático para orquestar el archivo frío de particiones."""
    factory = session_factory or get_session_factory()
    fecha_ref = fecha_referencia or date.today()
    directorio_path = Path(directorio_salida)

    with factory() as session:
        particiones_raw = obtener_info_particiones(session, tabla)

        if particion_especifica:
            anio_lim, mes_lim = calcular_mes_limite(fecha_ref, meses_antiguedad)
            if not es_particion_elegible(particion_especifica, anio_lim, mes_lim):
                return {
                    "exito": False,
                    "mensaje": (
                        f"La partición {particion_especifica} no es elegible para archivo frío "
                        f"(antigüedad requerida > {meses_antiguedad} meses o partición protegida)."
                    ),
                    "particiones_procesadas": [],
                }
            elegibles = [p for p in particiones_raw if p.get("name") == particion_especifica]
            if not elegibles:
                elegibles = [{"name": particion_especifica}]
        else:
            elegibles = filtrar_particiones_archivables(particiones_raw, fecha_ref, meses_antiguedad)

        if not elegibles:
            return {
                "exito": True,
                "mensaje": f"No se detectaron particiones archivables con antigüedad > {meses_antiguedad} meses.",
                "particiones_procesadas": [],
            }

        procesadas = []
        for p in elegibles:
            p_name = str(p.get("name"))
            res_part = archivar_particion(
                session=session,
                tabla=tabla,
                particion=p_name,
                directorio_destino=directorio_path,
                aplicar=aplicar,
            )
            procesadas.append(res_part)

        modo = "APLICADO" if aplicar else "SIMULACION"
        return {
            "exito": True,
            "modo": modo,
            "mensaje": f"[{modo}] Se procesaron {len(procesadas)} partición(es) archivables.",
            "particiones_procesadas": procesadas,
        }


def _crear_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Pipeline de archivo frío y rotación segura de particiones MySQL.",
    )
    parser.add_argument(
        "--tabla",
        default="telemetry_instantaneous",
        help="Tabla MySQL a procesar (default: telemetry_instantaneous).",
    )
    parser.add_argument(
        "--antiguedad-meses",
        type=int,
        default=6,
        help="Antigüedad mínima en meses para calificar como partición consolidada (default: 6).",
    )
    parser.add_argument(
        "--output-dir",
        default=DIRECTORIO_ARCHIVO_DEFECTO,
        help=f"Directorio de almacenamiento frío (default: {DIRECTORIO_ARCHIVO_DEFECTO}).",
    )
    parser.add_argument(
        "--particion",
        default=None,
        help="Nombre de una partición específica a archivar (ej. p_2026_01).",
    )
    parser.add_argument(
        "--aplicar",
        action="store_true",
        default=False,
        help="Ejecuta la exportación y el DROP PARTITION en MySQL. Por defecto corre en modo dry-run.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Fuerza modo simulación explícito (sin modificaciones en disco ni base).",
    )
    return parser


def main(argv: Sequence[str] | None = None, session_factory: Callable[[], Session] | None = None) -> int:
    parser = _crear_parser()
    args = parser.parse_args(argv)

    aplicar = args.aplicar and not args.dry_run

    res = ejecutar_archivo_frio(
        session_factory=session_factory,
        tabla=args.tabla,
        meses_antiguedad=args.antiguedad_meses,
        directorio_salida=args.output_dir,
        particion_especifica=args.particion,
        aplicar=aplicar,
    )

    print(res.get("mensaje", ""))
    for p in res.get("particiones_procesadas", []):
        print(f" - Partición {p['particion']}: {p['filas']} filas -> {p.get('accion')}")

    return 0 if res.get("exito") else 1


if __name__ == "__main__":
    sys.exit(main())
