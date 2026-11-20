"""scripts/mantenimiento_particiones.py — Mantenimiento preventivo de particiones MySQL.

Inspecciona information_schema.partitions en MySQL InnoDB para asegurar que
la tabla de telemetría cuente con un colchón preventivo de particiones mensuales.
Si restan menos de 60 días para que nuevos registros alcancen la partición de desborde
`p_futuro`, reorganiza la partición de forma idempotente extendiendo los meses requeridos.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from src.infrastructure.sqlalchemy.database import get_session_factory

PATRON_PARTICION_MES = re.compile(r"^p_(\d{4})_(\d{2})$")


def siguiente_mes(anio: int, mes: int) -> tuple[int, int]:
    """Retorna el año y mes correspondiente al mes subsiguiente."""
    if mes == 12:
        return anio + 1, 1
    return anio, mes + 1


def obtener_info_particiones(session: Session, tabla: str = "telemetry_instantaneous") -> list[dict[str, Any]]:
    """Consulta information_schema.partitions y devuelve la lista de particiones activas."""
    bind = session.get_bind()
    if bind.dialect.name != "mysql":
        return []

    sql = text(
        """
        SELECT PARTITION_NAME, PARTITION_DESCRIPTION, PARTITION_ORDINAL_POSITION
        FROM information_schema.partitions
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = :tabla
          AND PARTITION_NAME IS NOT NULL
        ORDER BY PARTITION_ORDINAL_POSITION ASC;
        """
    )
    filas = session.execute(sql, {"tabla": tabla}).fetchall()
    return [
        {
            "name": str(fila[0]),
            "description": str(fila[1]) if fila[1] is not None else None,
            "ordinal_position": fila[2],
        }
        for fila in filas
    ]


def _extraer_fecha_limite(particion: dict[str, Any]) -> date | None:
    """Extrae la fecha de corte superior a partir del nombre o description de la partición."""
    desc = particion.get("description")
    if desc and desc.isdigit():
        # En MySQL TO_DAYS('0001-01-01') = 366 vs Python date(1,1,1).toordinal() = 1 (offset 365)
        return date.fromordinal(int(desc) - 365)

    nombre = particion.get("name", "")
    match = PATRON_PARTICION_MES.match(nombre)
    if match:
        anio, mes = int(match.group(1)), int(match.group(2))
        sig_anio, sig_mes = siguiente_mes(anio, mes)
        return date(sig_anio, sig_mes, 1)

    return None


def evaluar_necesidad_particiones(
    particiones: list[dict[str, Any]],
    fecha_referencia: date | None = None,
    dias_umbral: int = 60,
    meses_crear: int = 6,
    tabla: str = "telemetry_instantaneous",
) -> tuple[bool, int, list[tuple[str, str]], str | None]:
    """Determina si restan menos de `dias_umbral` días antes de alcanzar `p_futuro`.

    Retorna:
      (necesita_reorganizacion, dias_restantes, nuevas_particiones, sql_ddl)
    """
    if fecha_referencia is None:
        fecha_referencia = date.today()

    particiones_regulares = [p for p in particiones if p.get("name") not in ("p_futuro", None)]
    if not particiones_regulares:
        return False, 0, [], None

    ultima_particion = particiones_regulares[-1]
    fecha_limite = _extraer_fecha_limite(ultima_particion)
    if fecha_limite is None:
        return False, 0, [], None

    dias_restantes = (fecha_limite - fecha_referencia).days
    if dias_restantes >= dias_umbral:
        return False, dias_restantes, [], None

    # Generar los meses subsiguientes a partir de la fecha de corte actual
    nuevas_particiones: list[tuple[str, str]] = []
    curr_anio = fecha_limite.year
    curr_mes = fecha_limite.month

    for _ in range(meses_crear):
        sig_anio, sig_mes = siguiente_mes(curr_anio, curr_mes)
        fecha_corte_mes = f"{sig_anio:04d}-{sig_mes:02d}-01"
        nombre_part = f"p_{curr_anio:04d}_{curr_mes:02d}"
        nuevas_particiones.append((nombre_part, fecha_corte_mes))
        curr_anio, curr_mes = sig_anio, sig_mes

    clauses = [f"  PARTITION {nom} VALUES LESS THAN (TO_DAYS('{corte}'))" for nom, corte in nuevas_particiones]
    clauses.append("  PARTITION p_futuro VALUES LESS THAN MAXVALUE")

    sql_ddl = f"ALTER TABLE {tabla} REORGANIZE PARTITION p_futuro INTO (\n" + ",\n".join(clauses) + "\n);"
    return True, dias_restantes, nuevas_particiones, sql_ddl


def ejecutar_mantenimiento(
    session_factory: Callable[[], Session] | None = None,
    tabla: str = "telemetry_instantaneous",
    dias_umbral: int = 60,
    meses_crear: int = 6,
    aplicar: bool = False,
    fecha_referencia: date | None = None,
) -> dict[str, Any]:
    """Inspecciona y ejecuta el mantenimiento preventivo de particiones."""
    if session_factory is None:
        session_factory = get_session_factory()

    with session_factory() as session:
        bind = session.get_bind()
        if bind.dialect.name != "mysql":
            return {
                "dialecto": bind.dialect.name,
                "ejecutado": False,
                "mensaje": f"Dialecto '{bind.dialect.name}' no requiere particionamiento nativo.",
            }

        particiones = obtener_info_particiones(session, tabla=tabla)
        necesita, dias_restantes, nuevas, sql_ddl = evaluar_necesidad_particiones(
            particiones,
            fecha_referencia=fecha_referencia,
            dias_umbral=dias_umbral,
            meses_crear=meses_crear,
            tabla=tabla,
        )

        resultado = {
            "dialecto": "mysql",
            "dias_restantes": dias_restantes,
            "dias_umbral": dias_umbral,
            "necesita_reorganizacion": necesita,
            "nuevas_particiones": [p[0] for p in nuevas],
            "sql_ddl": sql_ddl,
            "ejecutado": False,
        }

        if not necesita or not sql_ddl:
            resultado["mensaje"] = (
                f"Particionamiento al día: restan {dias_restantes} días (umbral: {dias_umbral} días)."
            )
            return resultado

        if aplicar:
            session.execute(text(sql_ddl))
            session.commit()
            resultado["ejecutado"] = True
            resultado["mensaje"] = (
                f"Partición p_futuro reorganizada con éxito en {tabla}. Creadas: {', '.join(p[0] for p in nuevas)}."
            )
        else:
            resultado["mensaje"] = (
                f"[SIMULACIÓN] Restan {dias_restantes} días (< {dias_umbral} días). "
                f"Se crearían: {', '.join(p[0] for p in nuevas)}."
            )

        return resultado


def _crear_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Mantenimiento preventivo de particiones de telemetría en MySQL.",
    )
    parser.add_argument(
        "--tabla",
        default="telemetry_instantaneous",
        help="Tabla MySQL a inspeccionar (default: telemetry_instantaneous).",
    )
    parser.add_argument(
        "--dias-umbral",
        type=int,
        default=60,
        help="Días mínimos antes de alcanzar p_futuro para disparar reorganización (default: 60).",
    )
    parser.add_argument(
        "--meses-crear",
        type=int,
        default=6,
        help="Cantidad de meses subsiguientes a incorporar en la reorganización (default: 6).",
    )
    parser.add_argument(
        "--aplicar",
        action="store_true",
        default=False,
        help="Aplica los cambios en MySQL. Por defecto corre en modo dry-run / simulación.",
    )
    parser.add_argument(
        "--archivar-frias",
        action="store_true",
        default=False,
        help="Ejecuta también el pipeline de archivo frío para particiones de más de 6 meses.",
    )
    parser.add_argument(
        "--output-dir",
        default="/var/backups/cold-storage/telemetry",
        help="Directorio de destino para particiones frías archivadas.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Modo simulación explícito (no altera el esquema).",
    )
    return parser


def main(argv: Sequence[str] | None = None, session_factory: Callable[[], Session] | None = None) -> int:
    parser = _crear_parser()
    args = parser.parse_args(argv)

    aplicar = args.aplicar and not args.dry_run

    res = ejecutar_mantenimiento(
        session_factory=session_factory,
        tabla=args.tabla,
        dias_umbral=args.dias_umbral,
        meses_crear=args.meses_crear,
        aplicar=aplicar,
    )

    print(res.get("mensaje", ""))
    if res.get("sql_ddl") and not aplicar:
        print("\nSentencia DDL planificada:")
        print(res["sql_ddl"])

    if args.archivar_frias:
        from scripts.archivar_particiones_frias import ejecutar_archivo_frio

        res_archivo = ejecutar_archivo_frio(
            session_factory=session_factory,
            tabla=args.tabla,
            directorio_salida=args.output_dir,
            aplicar=aplicar,
        )
        print("\n[Archivo Frío]")
        print(res_archivo.get("mensaje", ""))
        for p in res_archivo.get("particiones_procesadas", []):
            print(f" - Partición {p['particion']}: {p['filas']} filas -> {p.get('accion')}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
