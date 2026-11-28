#!/usr/bin/env python3
"""scripts/seed_activos_unifilar_desde_yaml.py — Sembrador de activos unifilares desde YAML a MySQL (issue #296).

Lee los `nodos_unifilar` declarados en GitOps (`data/organizaciones.yml` o estructura modular)
y los persiste de forma idempotente en la tabla `activos_unifilar` de la base de datos MySQL.

Uso:
    python scripts/seed_activos_unifilar_desde_yaml.py [--dry-run] [--planta-id PLANTA_ID]
"""

import argparse
import sys
from pathlib import Path

# Permitir ejecución directa del script
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from sqlalchemy.orm import Session  # noqa: E402

from src.domain.telemetria.entities import ActivoUnifilar, ahora_utc  # noqa: E402
from src.domain.telemetria.value_objects import (  # noqa: E402
    TipoActivoUnifilar,
    TipoNodoUnifilar,
)
from src.infrastructure.sqlalchemy.database import get_session_factory  # noqa: E402
from src.infrastructure.sqlalchemy.models import DeviceModel  # noqa: E402
from src.infrastructure.sqlalchemy.repositories.activos_unifilar_repository import (  # noqa: E402
    MySQLActivosUnifilarRepository,
)
from src.infrastructure.yaml.repositories.organizaciones_repository import (  # noqa: E402
    YamlOrganizacionesRepository,
)

_MAPEO_TIPO_YAML_A_ACTIVO: dict[TipoNodoUnifilar, TipoActivoUnifilar] = {
    TipoNodoUnifilar.TRANSFORMADOR: TipoActivoUnifilar.TRANSFORMADOR,
    TipoNodoUnifilar.TGBT: TipoActivoUnifilar.TGBT,
    TipoNodoUnifilar.SECCIONAL: TipoActivoUnifilar.TABLERO_SECCIONAL,
    TipoNodoUnifilar.CARGA: TipoActivoUnifilar.MAQUINA,
    TipoNodoUnifilar.ACOMETIDA: TipoActivoUnifilar.ACOMETIDA,
}


def sembrar_activos_unifilar(
    db: Session,
    yaml_repo: YamlOrganizacionesRepository,
    dry_run: bool = False,
    filtro_planta_id: str | None = None,
) -> int:
    repo_activos = MySQLActivosUnifilarRepository(db)
    plantas = yaml_repo.listar_plantas()

    if filtro_planta_id:
        plantas = [p for p in plantas if p.id == filtro_planta_id]
        if not plantas:
            print(f"⚠️  Planta '{filtro_planta_id}' no encontrada en el repositorio YAML.")
            return 0

    total_procesados = 0
    ahora = ahora_utc()

    for planta in plantas:
        nodos_yaml = yaml_repo.obtener_nodos_unifilar(planta.id)
        if not nodos_yaml:
            continue

        print(f"📦 Procesando planta '{planta.nombre}' ({planta.id}) con {len(nodos_yaml)} nodos...")

        for n in nodos_yaml:
            tipo_activo = _MAPEO_TIPO_YAML_A_ACTIVO.get(n.tipo, TipoActivoUnifilar.TABLERO_SECCIONAL)

            pos_x = float(n.coordenadas.x) if n.coordenadas else None
            pos_y = float(n.coordenadas.y) if n.coordenadas else None
            ancho = float(n.coordenadas.ancho) if n.coordenadas and n.coordenadas.ancho else None
            alto = getattr(n.coordenadas, "alto", None)
            alto_f = float(alto) if alto is not None else None

            potencia_kw = n.potencia_nominal_kw or n.potencia_contratada_punta_kw or n.capacidad_convenida_kw
            orientacion = n.coordenadas.orientacion if n.coordenadas else None

            activo = ActivoUnifilar(
                id=n.id,
                planta_id=n.planta_id,
                nombre=n.nombre,
                tipo=tipo_activo,
                tension_nominal_v=float(n.tension_nominal_v),
                parent_id=n.parent_id,
                device_id=n.device_id,
                potencia_nominal_kw=float(potencia_kw) if potencia_kw is not None else None,
                capacidad_nominal_kva=(float(n.capacidad_nominal_kva) if n.capacidad_nominal_kva is not None else None),
                categoria_uso=n.categoria_uso,
                uso_significativo=n.uso_significativo,
                posicion_x=pos_x,
                posicion_y=pos_y,
                ancho=ancho,
                alto=alto_f,
                orden=n.orden,
                potencia_contratada_punta_kw=(
                    float(n.potencia_contratada_punta_kw) if n.potencia_contratada_punta_kw is not None else None
                ),
                potencia_contratada_fuera_punta_kw=(
                    float(n.potencia_contratada_fuera_punta_kw)
                    if n.potencia_contratada_fuera_punta_kw is not None
                    else None
                ),
                capacidad_convenida_kw=(
                    float(n.capacidad_convenida_kw) if n.capacidad_convenida_kw is not None else None
                ),
                esquema_potencia=n.esquema_potencia,
                categoria_tarifaria=n.categoria_tarifaria,
                distribuidora=n.distribuidora,
                penalizacion_reactiva_aplica=n.penalizacion_reactiva_aplica,
                interruptor_cabecera=n.interruptor_cabecera,
                metadatos_placa=n.metadatos_placa,
                fuente_dato=n.fuente_dato,
                notas_metrologicas=n.notas_metrologicas,
                orientacion=orientacion,
                es_pasante=n.es_pasante,
                creado_en=ahora,
                actualizado_en=ahora,
            )

            if dry_run:
                print(f"  [DRY-RUN] Guardaría activo '{activo.id}' ({activo.nombre}) tipo {activo.tipo.value}")
            else:
                repo_activos.guardar(activo)
                if n.device_id:
                    dev = db.query(DeviceModel).filter(DeviceModel.id == n.device_id).first()
                    if dev and dev.tension_nominal_v is None:
                        dev.tension_nominal_v = float(n.tension_nominal_v)
                print(f"  [SEEDED] Activo '{activo.id}' guardado/sincronizado con éxito.")

            total_procesados += 1

    if not dry_run:
        db.commit()

    return total_procesados


def main() -> None:
    parser = argparse.ArgumentParser(description="Sembrar activos unifilares desde YAML a MySQL.")
    parser.add_argument("--dry-run", action="store_true", help="Simular sin escribir en la base de datos.")
    parser.add_argument("--forzar", action="store_true", help="Forzar la escritura real en la base de datos.")
    parser.add_argument("--planta-id", type=str, default=None, help="Filtrar por ID de planta.")
    args = parser.parse_args()

    # Precedencia fail-safe: dry-run simula siempre; requiere --forzar o ausencia de --dry-run
    es_dry_run = args.dry_run or not args.forzar

    yaml_repo = YamlOrganizacionesRepository()
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        total = sembrar_activos_unifilar(db, yaml_repo, dry_run=es_dry_run, filtro_planta_id=args.planta_id)
        modo = "Simulación (DRY-RUN)" if es_dry_run else "Ejecución real"
        print(f"\n✅ Finalizado ({modo}): {total} activos procesados.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
