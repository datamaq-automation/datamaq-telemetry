#!/usr/bin/env python3
"""scripts/migrar_organizaciones_yaml_a_sql.py — ETL idempotente para migrar topología de YAML a MySQL.

Uso:
    python scripts/migrar_organizaciones_yaml_a_sql.py --dry-run
    python scripts/migrar_organizaciones_yaml_a_sql.py --forzar
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

# Permitir ejecución directa del script
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.domain.topologia.entities import (  # noqa: E402
    Organizacion,
    Planta,
    ZonaPlanta,
)
from src.domain.topologia.value_objects import (  # noqa: E402
    CUIT,
    CoordenadasPlano2D,
    DimensionPlano2D,
    EmailContacto,
)
from src.infrastructure.sqlalchemy.database import get_session_factory  # noqa: E402
from src.infrastructure.sqlalchemy.topologia_uow import MySQLUnitOfWork  # noqa: E402
from src.infrastructure.yaml.repositories.organizaciones_repository import (  # noqa: E402
    cargar_organizaciones_completas,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("migrar_topologia")


def transformar_datos_yaml(
    data_dir: str = "data",
) -> tuple[list[Organizacion], list[Planta]]:
    """Extrae datos de organizaciones.yml y los transforma a Agregados de Dominio de Topología."""
    raw_orgs = cargar_organizaciones_completas(data_dir)
    organizaciones: list[Organizacion] = []
    plantas: list[Planta] = []

    for raw in raw_orgs:
        org_id = str(raw["id"])
        nombre_org = str(raw.get("nombre") or "").strip()

        # Value Objects seguros
        cuit_raw = raw.get("cuit")
        cuit_vo: CUIT | None = None
        if cuit_raw:
            try:
                cuit_vo = CUIT(str(cuit_raw))
            except Exception as e:
                logger.warning("CUIT inválido en organización '%s' (%s): %s", org_id, cuit_raw, e)

        email_raw = raw.get("email_contacto")
        email_vo: EmailContacto | None = None
        if email_raw:
            try:
                email_vo = EmailContacto(str(email_raw))
            except Exception as e:
                logger.warning("Email inválido en organización '%s' (%s): %s", org_id, email_raw, e)

        org = Organizacion(
            id=org_id,
            nombre=nombre_org or f"Organizacion {org_id}",
            cuit=cuit_vo,
            email_contacto=email_vo,
            telefono_contacto=raw.get("telefono_contacto"),
            es_cooperativa=bool(raw.get("es_cooperativa", False)),
        )
        organizaciones.append(org)

        for p_raw in raw.get("plantas", []):
            planta_id = str(p_raw["id"])
            nombre_planta = str(p_raw.get("nombre") or f"Planta {planta_id}").strip()

            planta = Planta(
                id=planta_id,
                organizacion_id=org_id,
                nombre=nombre_planta,
                slug=p_raw.get("slug"),
                direccion=p_raw.get("direccion"),
                latitud=float(p_raw["latitud"]) if p_raw.get("latitud") is not None else None,
                longitud=float(p_raw["longitud"]) if p_raw.get("longitud") is not None else None,
                layout_svg_url=p_raw.get("layout_svg_url"),
            )

            # Cargar zonas
            for z_raw in p_raw.get("zonas", []):
                coords = z_raw.get("coordenadas") or {}
                try:
                    zona = ZonaPlanta(
                        id=str(z_raw["id"]),
                        nombre=str(z_raw.get("nombre") or z_raw["id"]),
                        posicion=CoordenadasPlano2D(
                            float(coords.get("x", 0.0)),
                            float(coords.get("y", 0.0)),
                        ),
                        dimension=DimensionPlano2D(
                            float(coords.get("ancho", 10.0)),
                            float(coords.get("alto", 10.0)),
                        ),
                    )
                    planta.agregar_zona(zona)
                except Exception as e:
                    logger.warning("Zona inválida en planta '%s': %s", planta_id, e)

            # Cargar layouts de dispositivos
            for d_raw in p_raw.get("dispositivos_layout", []):
                pos = d_raw.get("posicion") or {}
                dev_id = str(d_raw.get("dispositivo_id") or d_raw.get("device_id") or "")
                if not dev_id:
                    continue
                try:
                    planta.posicionar_dispositivo(
                        device_id=dev_id,
                        posicion=CoordenadasPlano2D(
                            float(pos.get("x", 0.0)),
                            float(pos.get("y", 0.0)),
                        ),
                        zona_id=str(d_raw["zona_id"]) if d_raw.get("zona_id") else None,
                        layout_id=str(d_raw["id"]) if d_raw.get("id") else None,
                    )
                except Exception as e:
                    logger.warning("Layout inválido en planta '%s' para '%s': %s", planta_id, dev_id, e)

            plantas.append(planta)

    return organizaciones, plantas


def ejecutar_migracion(
    data_dir: str = "data",
    dry_run: bool = True,
    forzar: bool = False,
    session: Any = None,
) -> dict[str, int]:
    """Ejecuta el proceso ETL idempotente cargando los agregados en MySQL dentro de una transacción atómica."""
    logger.info("Iniciando extracción y transformación desde '%s'...", data_dir)
    organizaciones, plantas = transformar_datos_yaml(data_dir)

    total_zonas = sum(len(p.zonas) for p in plantas)
    total_layouts = sum(len(p.dispositivos_layout) for p in plantas)

    logger.info(
        "Datos transformados: %d organizaciones, %d plantas, %d zonas, %d layouts.",
        len(organizaciones),
        len(plantas),
        total_zonas,
        total_layouts,
    )

    if dry_run or not forzar:
        logger.info("[DRY-RUN] Simulación completa. No se aplicaron cambios en la base de datos.")
        return {
            "organizaciones": len(organizaciones),
            "plantas": len(plantas),
            "zonas": total_zonas,
            "dispositivos_layout": total_layouts,
            "guardados": 0,
        }

    # Ejecución real en MySQL
    def _persistir(db_sess: Any) -> int:
        uow = MySQLUnitOfWork(db_sess)
        with uow:
            for org in organizaciones:
                uow.organizaciones.guardar(org)
            for planta in plantas:
                uow.plantas.guardar(planta)
            uow.commit()

        return len(organizaciones) + len(plantas)

    if session is not None:
        guardados = _persistir(session)
    else:
        session_factory = get_session_factory()
        with session_factory() as db_sess:
            guardados = _persistir(db_sess)

    logger.info(
        "✓ Migración completada exitosamente: %d agregados persistidos de forma atómica.",
        guardados,
    )

    return {
        "organizaciones": len(organizaciones),
        "plantas": len(plantas),
        "zonas": total_zonas,
        "dispositivos_layout": total_layouts,
        "guardados": guardados,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="ETL de migración idempotente de Topología YAML a MySQL.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Simula la migración reportando agregados sin escribir en base de datos.",
    )
    parser.add_argument(
        "--forzar",
        action="store_true",
        default=False,
        help="Aplica la migración definitiva en MySQL confirmando la transacción.",
    )
    parser.add_argument(
        "--data-dir",
        type=str,
        default="data",
        help="Directorio donde reside organizaciones.yml (default: 'data').",
    )

    args = parser.parse_args()

    # Precedencia fail-safe: --dry-run manda siempre. Solo escribe si --forzar está presente y --dry-run es False.
    if args.dry_run:
        es_dry_run = True
        es_forzar = False
    else:
        es_dry_run = not args.forzar
        es_forzar = bool(args.forzar)

    res = ejecutar_migracion(
        data_dir=args.data_dir,
        dry_run=es_dry_run,
        forzar=es_forzar,
    )
    print(f"Resumen de migración: {res}")


if __name__ == "__main__":
    main()
