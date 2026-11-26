#!/usr/bin/env python3
"""scripts/verificar_paridad_organizaciones.py — Verificador formal de paridad entre YAML y MySQL.

Compara campo por campo la salida del repositorio antiguo (YamlOrganizacionesRepository)
contra el nuevo repositorio relacional (MySQLOrganizacionesRepository / MySQLPlantasRepository).

Uso:
    python scripts/verificar_paridad_organizaciones.py
    python scripts/verificar_paridad_organizaciones.py --data-dir data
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

from src.infrastructure.sqlalchemy.database import get_session_factory  # noqa: E402
from src.infrastructure.sqlalchemy.repositories.topologia_repositories import (  # noqa: E402
    MySQLOrganizacionesRepository,
    MySQLPlantasRepository,
)
from src.infrastructure.yaml.repositories.organizaciones_repository import (  # noqa: E402
    YamlOrganizacionesRepository,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("verificar_paridad")


def verificar_paridad(
    data_dir: str = "data",
    session: Any = None,
) -> tuple[bool, list[str]]:
    """Compara campo por campo los repositorios YAML y MySQL, reportando cualquier discrepancia."""
    discrepancias: list[str] = []

    repo_yaml = YamlOrganizacionesRepository(data_dir=data_dir)

    def _ejecutar_comparacion(db_sess: Any) -> None:
        repo_mysql_org = MySQLOrganizacionesRepository(db_sess)
        repo_mysql_planta = MySQLPlantasRepository(db_sess)

        # 1. Comparar Organizaciones
        orgs_yaml = {o.id: o for o in repo_yaml.listar_organizaciones()}
        orgs_mysql = {o.id: o for o in repo_mysql_org.listar_todas()}

        if set(orgs_yaml.keys()) != set(orgs_mysql.keys()):
            faltantes_en_mysql = set(orgs_yaml.keys()) - set(orgs_mysql.keys())
            sobrantes_en_mysql = set(orgs_mysql.keys()) - set(orgs_yaml.keys())
            if faltantes_en_mysql:
                discrepancias.append(f"Organizaciones faltantes en MySQL: {faltantes_en_mysql}")
            if sobrantes_en_mysql:
                discrepancias.append(f"Organizaciones sobrantes en MySQL: {sobrantes_en_mysql}")

        for o_id, o_yaml in orgs_yaml.items():
            if o_id not in orgs_mysql:
                continue
            o_sql = orgs_mysql[o_id]
            if o_yaml.nombre != o_sql.nombre:
                discrepancias.append(f"Org '{o_id}' nombre difiere: YAML='{o_yaml.nombre}' vs SQL='{o_sql.nombre}'")
            if (o_yaml.cuit or None) != (o_sql.cuit.valor if o_sql.cuit else None):
                discrepancias.append(f"Org '{o_id}' CUIT difiere: YAML='{o_yaml.cuit}' vs SQL='{o_sql.cuit}'")
            if (o_yaml.email_contacto or None) != (str(o_sql.email_contacto) if o_sql.email_contacto else None):
                discrepancias.append(
                    f"Org '{o_id}' email difiere: YAML='{o_yaml.email_contacto}' vs SQL='{o_sql.email_contacto}'"
                )
            if (o_yaml.telefono_contacto or None) != (o_sql.telefono_contacto or None):
                discrepancias.append(
                    f"Org '{o_id}' teléfono difiere: YAML='{o_yaml.telefono_contacto}' vs SQL='{o_sql.telefono_contacto}'"
                )
            if bool(o_yaml.es_cooperativa) != bool(o_sql.es_cooperativa):
                discrepancias.append(
                    f"Org '{o_id}' es_cooperativa difiere: YAML={o_yaml.es_cooperativa} vs SQL={o_sql.es_cooperativa}"
                )

        # 2. Comparar Plantas
        plantas_yaml = {p.id: p for p in repo_yaml.listar_plantas()}

        # Recuperar todas las plantas de MySQL
        plantas_mysql_lista = []
        for o_id in orgs_mysql:
            plantas_mysql_lista.extend(repo_mysql_planta.listar_por_organizacion(o_id))
        plantas_mysql = {p.id: p for p in plantas_mysql_lista}

        if set(plantas_yaml.keys()) != set(plantas_mysql.keys()):
            faltantes_en_mysql = set(plantas_yaml.keys()) - set(plantas_mysql.keys())
            sobrantes_en_mysql = set(plantas_mysql.keys()) - set(plantas_yaml.keys())
            if faltantes_en_mysql:
                discrepancias.append(f"Plantas faltantes en MySQL: {faltantes_en_mysql}")
            if sobrantes_en_mysql:
                discrepancias.append(f"Plantas sobrantes en MySQL: {sobrantes_en_mysql}")

        for p_id, p_yaml in plantas_yaml.items():
            if p_id not in plantas_mysql:
                continue
            p_sql = plantas_mysql[p_id]
            if p_yaml.nombre != p_sql.nombre:
                discrepancias.append(f"Planta '{p_id}' nombre difiere: YAML='{p_yaml.nombre}' vs SQL='{p_sql.nombre}'")
            if p_yaml.organizacion_id != p_sql.organizacion_id:
                discrepancias.append(
                    f"Planta '{p_id}' org_id difiere: YAML='{p_yaml.organizacion_id}' vs SQL='{p_sql.organizacion_id}'"
                )
            if (p_yaml.direccion or None) != (p_sql.direccion or None):
                discrepancias.append(
                    f"Planta '{p_id}' dirección difiere: YAML='{p_yaml.direccion}' vs SQL='{p_sql.direccion}'"
                )

            # Comparar zonas
            zonas_yaml_map = {z.id: z for z in repo_yaml.obtener_zonas_planta(p_id)}
            zonas_sql_map = {z.id: z for z in p_sql.zonas}
            if set(zonas_yaml_map.keys()) != set(zonas_sql_map.keys()):
                discrepancias.append(
                    f"Planta '{p_id}' zonas difieren en IDs: YAML={set(zonas_yaml_map.keys())} vs SQL={set(zonas_sql_map.keys())}"
                )
            for z_id, z_y in zonas_yaml_map.items():
                if z_id in zonas_sql_map:
                    z_s = zonas_sql_map[z_id]
                    if z_y.nombre != z_s.nombre:
                        discrepancias.append(f"Zona '{z_id}' nombre difiere: YAML='{z_y.nombre}' vs SQL='{z_s.nombre}'")
                    x_y = getattr(z_y.coordenadas, "x_porcentaje", getattr(z_y.coordenadas, "x", 0.0))
                    y_y = getattr(z_y.coordenadas, "y_porcentaje", getattr(z_y.coordenadas, "y", 0.0))
                    if abs(x_y - z_s.posicion.x) > 0.01 or abs(y_y - z_s.posicion.y) > 0.01:
                        discrepancias.append(
                            f"Zona '{z_id}' posición difiere: YAML=({x_y}, {y_y}) vs SQL=({z_s.posicion.x}, {z_s.posicion.y})"
                        )
                    w_y = getattr(z_y.coordenadas, "ancho_porcentaje", getattr(z_y.coordenadas, "ancho", 0.0))
                    h_y = getattr(z_y.coordenadas, "alto_porcentaje", getattr(z_y.coordenadas, "alto", 0.0))
                    if abs(w_y - z_s.dimension.ancho) > 0.01 or abs(h_y - z_s.dimension.alto) > 0.01:
                        discrepancias.append(
                            f"Zona '{z_id}' dimensión difiere: YAML=({w_y}, {h_y}) vs SQL=({z_s.dimension.ancho}, {z_s.dimension.alto})"
                        )

            # Comparar layouts
            layouts_yaml_map = {
                str(getattr(d, "dispositivo_id", getattr(d, "device_id", ""))): d
                for d in repo_yaml.obtener_dispositivos_layout(p_id)
            }
            layouts_sql_map = {d.device_id: d for d in p_sql.dispositivos_layout}
            if set(layouts_yaml_map.keys()) != set(layouts_sql_map.keys()):
                discrepancias.append(
                    f"Planta '{p_id}' layouts difieren en devices: YAML={set(layouts_yaml_map.keys())} vs SQL={set(layouts_sql_map.keys())}"
                )
            for d_dev_id, d_y in layouts_yaml_map.items():
                if d_dev_id in layouts_sql_map:
                    d_s = layouts_sql_map[d_dev_id]
                    if (d_y.zona_id or None) != (d_s.zona_id or None):
                        discrepancias.append(
                            f"Layout '{d_dev_id}' zona_id difiere: YAML='{d_y.zona_id}' vs SQL='{d_s.zona_id}'"
                        )
                    x_y = getattr(d_y.posicion, "x_porcentaje", getattr(d_y.posicion, "x", 0.0))
                    y_y = getattr(d_y.posicion, "y_porcentaje", getattr(d_y.posicion, "y", 0.0))
                    if abs(x_y - d_s.posicion.x) > 0.01 or abs(y_y - d_s.posicion.y) > 0.01:
                        discrepancias.append(
                            f"Layout '{d_dev_id}' posición difiere: YAML=({x_y}, {y_y}) vs SQL=({d_s.posicion.x}, {d_s.posicion.y})"
                        )

            # Comparar activos unifilares (#296 / #324)
            from src.infrastructure.sqlalchemy.repositories.activos_unifilar_repository import (
                MySQLActivosUnifilarRepository,
            )

            repo_activos = MySQLActivosUnifilarRepository(db_sess)
            activos_sql = {a.id: a for a in repo_activos.listar_por_planta(p_id)}
            nodos_yaml = {n.id: n for n in repo_yaml.obtener_nodos_unifilar(p_id)}
            if set(nodos_yaml.keys()) != set(activos_sql.keys()):
                discrepancias.append(
                    f"Planta '{p_id}' unifilar difiere en IDs: YAML={set(nodos_yaml.keys())} vs SQL={set(activos_sql.keys())}"
                )
            for n_id, n_y in nodos_yaml.items():
                if n_id in activos_sql:
                    a_s = activos_sql[n_id]
                    if n_y.nombre != a_s.nombre:
                        discrepancias.append(
                            f"Activo unifilar '{n_id}' nombre difiere: YAML='{n_y.nombre}' vs SQL='{a_s.nombre}'"
                        )
                    if (n_y.parent_id or None) != (a_s.parent_id or None):
                        discrepancias.append(
                            f"Activo unifilar '{n_id}' padre difiere: YAML='{n_y.parent_id}' vs SQL='{a_s.parent_id}'"
                        )
                    if (n_y.device_id or None) != (a_s.device_id or None):
                        discrepancias.append(
                            f"Activo unifilar '{n_id}' dispositivo difiere: YAML='{n_y.device_id}' vs SQL='{a_s.device_id}'"
                        )

    if session is not None:
        _ejecutar_comparacion(session)
    else:
        session_factory = get_session_factory()
        with session_factory() as db_sess:
            _ejecutar_comparacion(db_sess)

    es_par = len(discrepancias) == 0
    return es_par, discrepancias


def main() -> None:
    parser = argparse.ArgumentParser(description="Verificador formal de paridad entre Topología YAML y MySQL.")
    parser.add_argument(
        "--data-dir",
        type=str,
        default="data",
        help="Directorio donde reside organizaciones.yml (default: 'data').",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        default=False,
        help="Modo estricto: falla con código 1 si se detecta cualquier discrepancia.",
    )

    args = parser.parse_args()

    logger.info("Iniciando auditoría de paridad formal (YAML ↔ MySQL)...")
    es_par, discrepancias = verificar_paridad(data_dir=args.data_dir)

    if es_par:
        print("✓ [PARIDAD 100% GREEN] Cero discrepancias detectadas entre YAML y MySQL.")
        sys.exit(0)
    else:
        print(f"✗ [FALLO DE PARIDAD] Se detectaron {len(discrepancias)} discrepancias:")
        for disc in discrepancias:
            print(f"  - {disc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
