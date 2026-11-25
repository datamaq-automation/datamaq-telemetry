"""scripts/exportar_organizaciones_yaml.py — Exportación y respaldo de calibración a YAML para GitOps."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.infrastructure.sqlalchemy.database import get_session_factory  # noqa: E402
from src.infrastructure.sqlalchemy.models import (  # noqa: E402
    DeviceModel,
    FacilityModel,
    OrganizationModel,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("exportar_yaml")


def _normalizar_mac(mac: str | None) -> str:
    if not mac:
        return ""
    return str(mac).strip().replace(":", "").replace("-", "").replace(".", "").upper()


def _actualizar_medidor_existente(medidor: dict[str, Any], dev: DeviceModel) -> None:
    if dev.orden_fases is not None:
        medidor["orden_fases"] = dev.orden_fases
    medidor["invertido"] = bool(dev.invertido)
    if dev.polaridad_ti is not None:
        medidor["polaridad_ti"] = dev.polaridad_ti
    if dev.offsets_angulares is not None:
        medidor["offsets_angulares"] = dev.offsets_angulares
    if dev.ct_ratio is not None:
        medidor["ct_ratio"] = float(dev.ct_ratio)


def _actualizar_yaml_existente(
    contenido_yaml: dict[str, Any],
    dev_by_id: dict[str, DeviceModel],
    dev_by_mac: dict[str, DeviceModel],
) -> int:
    actualizados = 0
    for org in contenido_yaml.get("organizaciones", []):
        for planta in org.get("plantas", []):
            for medidor in planta.get("medidores", []):
                disp_id = medidor.get("dispositivo_id")
                disp_mac = _normalizar_mac(medidor.get("device_uid"))
                dev = dev_by_id.get(disp_id) or dev_by_mac.get(disp_mac)
                if dev:
                    _actualizar_medidor_existente(medidor, dev)
                    actualizados += 1
    return actualizados


def _construir_yaml_desde_db(db: Session) -> dict[str, Any]:
    organizaciones_db = db.query(OrganizationModel).all()
    plantas_db = db.query(FacilityModel).all()
    dispositivos_db = db.query(DeviceModel).all()

    devs_por_planta: dict[str, list[DeviceModel]] = {}
    for d in dispositivos_db:
        if d.facility_id:
            devs_por_planta.setdefault(d.facility_id, []).append(d)

    plantas_por_org: dict[str, list[FacilityModel]] = {}
    for p in plantas_db:
        if p.organization_id:
            plantas_por_org.setdefault(p.organization_id, []).append(p)

    org_list: list[dict[str, Any]] = []
    for org in organizaciones_db:
        plantas_list: list[dict[str, Any]] = []
        for p in plantas_por_org.get(org.id, []):
            medidores_list: list[dict[str, Any]] = []
            for d in devs_por_planta.get(p.id, []):
                medidor_data = {
                    "id": f"meter-{d.id[:8]}",
                    "dispositivo_id": d.id,
                    "device_uid": d.device_uid,
                    "tag_ubicacion": d.tag_location or d.name,
                    "tipo_instalacion": d.installation_type,
                    "fases_con_ti": d.phases_with_ct,
                    "orden_fases": d.orden_fases,
                    "invertido": bool(d.invertido),
                    "polaridad_ti": d.polaridad_ti,
                    "offsets_angulares": d.offsets_angulares,
                }
                if d.ct_ratio is not None:
                    medidor_data["ct_ratio"] = float(d.ct_ratio)
                medidores_list.append(medidor_data)
            plantas_list.append({"id": p.id, "nombre": p.name, "medidores": medidores_list})
        org_list.append({"id": org.id, "nombre": org.id, "plantas": plantas_list})

    return {"organizaciones": org_list}


def exportar_organizaciones_yaml(
    db: Session,
    output_path: Path | str = "data/organizaciones.yml",
    dry_run: bool = False,
) -> dict[str, Any]:
    out_path = Path(output_path)
    dispositivos = db.query(DeviceModel).all()
    dev_by_id = {d.id: d for d in dispositivos}
    dev_by_mac = {_normalizar_mac(d.device_uid): d for d in dispositivos}

    if out_path.exists():
        with open(out_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        conteo = _actualizar_yaml_existente(data, dev_by_id, dev_by_mac)
        logger.info(f"Actualizados {conteo} medidores en el archivo existente '{out_path}'.")
    else:
        data = _construir_yaml_desde_db(db)
        logger.info(f"Generado esquema completo desde BD para nuevo archivo '{out_path}'.")

    if not dry_run:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            yaml.dump(data, f, sort_keys=False, allow_unicode=True, default_flow_style=False)
        logger.info(f"Respaldo persistido exitosamente en '{out_path}'.")
    else:
        logger.info("Modo --dry-run activado: no se escribieron cambios en disco.")

    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="data/organizaciones.yml", help="Ruta de destino del YAML")
    parser.add_argument("--dry-run", action="store_true", help="Simula la exportación sin escribir a disco")
    args = parser.parse_args()

    session_factory = get_session_factory()
    db = session_factory()
    try:
        data = exportar_organizaciones_yaml(db, output_path=args.output, dry_run=args.dry_run)
        if args.dry_run:
            print(yaml.dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False))
    finally:
        db.close()


if __name__ == "__main__":
    main()
