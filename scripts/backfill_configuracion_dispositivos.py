"""scripts/backfill_configuracion_dispositivos.py — Backfill seguro e idempotente de calibración de TI en devices.

Puebla las nuevas columnas introducidas en devices (orden_fases, invertido, polaridad_ti, offsets_angulares)
a partir de las definiciones de data/organizaciones.yml sin alterar IDs primarios, ni planta_id, ni borrar filas.

Uso:
    python scripts/backfill_configuracion_dispositivos.py [--dry-run] [--yaml data/organizaciones.yml]
"""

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

from src.infrastructure.sqlalchemy.database import get_db_session  # noqa: E402
from src.infrastructure.sqlalchemy.models import DeviceModel  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("backfill_dispositivos")


def _normalizar_mac(mac: str | None) -> str:
    """Normaliza dirección MAC a 12 caracteres hexadecimales en mayúsculas."""
    if not mac:
        return ""
    return str(mac).strip().replace(":", "").replace("-", "").replace(".", "").upper()


def _parse_orden_fases(medidor: dict[str, Any]) -> str | None:
    """Extrae y normaliza orden_fases (o asociacion_tension_corriente) a 'R-S-T'."""
    raw = medidor.get("orden_fases") or medidor.get("asociacion_tension_corriente")
    if not raw:
        return None
    if isinstance(raw, list):
        partes = [str(p).strip().upper() for p in raw if str(p).strip()]
        return "-".join(partes) if partes else None
    if isinstance(raw, str):
        partes = [p.strip().upper() for p in raw.replace(",", "-").split("-") if p.strip()]
        return "-".join(partes) if partes else None
    return None


def _parse_fases_lista(medidor: dict[str, Any]) -> list[str]:
    """Obtiene la lista de fases activas con TI declaradas en el medidor."""
    fases_raw = medidor.get("fases_con_ti", "R,S,T")
    if isinstance(fases_raw, list):
        return [str(f).strip().upper() for f in fases_raw if str(f).strip()]
    if isinstance(fases_raw, str):
        return [f.strip().upper() for f in fases_raw.split(",") if f.strip()]
    return ["R", "S", "T"]


def _parse_polaridad_ti(medidor: dict[str, Any], invertido: bool) -> dict[str, bool] | None:
    """Extrae estructura de polaridad_ti por fase (True = directa, False = invertida)."""
    raw = medidor.get("polaridad_ti")
    if isinstance(raw, dict):
        return {str(k).strip().upper(): bool(v) for k, v in raw.items()}
    if isinstance(raw, bool):
        fases = _parse_fases_lista(medidor)
        return {f: not raw for f in fases}

    # Derivación a partir de fases_con_ti y fases invertidas si no está explícito
    fases = _parse_fases_lista(medidor)
    inv_raw = medidor.get("ct_fases_invertidas") or medidor.get("ct_inverted_phases") or ""
    fases_inv = [f.strip().upper() for f in str(inv_raw).split(",") if f.strip()]
    return {f: (f not in fases_inv and not invertido) for f in fases}


def _parse_offsets_angulares(medidor: dict[str, Any]) -> dict[str, float] | None:
    """Extrae offsets angulares por fase desde dict o string 'R:-60,S:60'."""
    raw = medidor.get("offsets_angulares")
    if isinstance(raw, dict):
        return {str(k).strip().upper(): float(v) for k, v in raw.items()}

    corr_raw = medidor.get("correccion_angular_fases") or medidor.get("ct_phase_angle_offsets")
    if not corr_raw:
        return None

    offsets: dict[str, float] = {}
    for item in str(corr_raw).split(","):
        if ":" in item:
            fase, ang = item.split(":", 1)
            try:
                offsets[fase.strip().upper()] = float(ang.strip())
            except ValueError:
                pass

    if not offsets:
        return None

    fases_activas = _parse_fases_lista(medidor)
    for f in fases_activas:
        if f not in offsets:
            offsets[f] = 0.0
    return offsets


def _extraer_medidores_yaml(yaml_path: Path) -> list[dict[str, Any]]:
    """Lee defensivamente el archivo YAML y retorna lista plana de configuraciones de medidores."""
    if not yaml_path.exists():
        logger.warning(f"No se encontró el archivo YAML en {yaml_path}")
        return []

    with open(yaml_path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    medidores: list[dict[str, Any]] = []
    for org in data.get("organizaciones", []):
        for planta in org.get("plantas", []):
            for med in planta.get("medidores", []):
                if isinstance(med, dict):
                    medidores.append(med)
    return medidores


def _buscar_dispositivo_db(devices: list[DeviceModel], medidor_yaml: dict[str, Any]) -> DeviceModel | None:
    """Busca dispositivo en DB por clave compuesta (device_uid, medidor_id) o fallback por id."""
    target_uid = _normalizar_mac(medidor_yaml.get("device_uid"))
    target_medidor_id = int(medidor_yaml.get("medidor_id", 0))
    target_disp_id = str(medidor_yaml.get("dispositivo_id") or "")

    if target_uid:
        for dev in devices:
            if _normalizar_mac(dev.device_uid) == target_uid and int(dev.medidor_id) == target_medidor_id:
                return dev

    if target_disp_id:
        for dev in devices:
            if str(dev.id) == target_disp_id:
                return dev

    return None


def backfill_dispositivos(session: Session, yaml_path: Path | str, dry_run: bool = False) -> tuple[int, int, int]:
    """Puebla de forma idempotente las columnas de calibración en la tabla devices.

    Retorna: (total_procesados, actualizados, sin_cambios).
    """
    path_obj = Path(yaml_path)
    medidores_yaml = _extraer_medidores_yaml(path_obj)
    devices_db = session.query(DeviceModel).all()

    total = len(medidores_yaml)
    actualizados = 0
    sin_cambios = 0

    for med in medidores_yaml:
        dev = _buscar_dispositivo_db(devices_db, med)
        if not dev:
            logger.info(
                f"Medidor {med.get('id')} (MAC={med.get('device_uid')}, ID={med.get('dispositivo_id')}) no existe en DB. Omitiendo."
            )
            continue

        nuevo_orden = _parse_orden_fases(med)
        nuevo_inv = bool(med.get("invertido", False))
        nueva_pol = _parse_polaridad_ti(med, nuevo_inv)
        nuevos_offsets = _parse_offsets_angulares(med)

        cambios: dict[str, tuple[Any, Any]] = {}
        if dev.orden_fases != nuevo_orden:
            cambios["orden_fases"] = (dev.orden_fases, nuevo_orden)
        if dev.invertido != nuevo_inv:
            cambios["invertido"] = (dev.invertido, nuevo_inv)
        if dev.polaridad_ti != nueva_pol:
            cambios["polaridad_ti"] = (dev.polaridad_ti, nueva_pol)
        if dev.offsets_angulares != nuevos_offsets:
            cambios["offsets_angulares"] = (dev.offsets_angulares, nuevos_offsets)

        if cambios:
            logger.info(
                f"[ACTUALIZAR] Device id={dev.id} ({dev.device_uid}, medidor_id={dev.medidor_id}) cambios={cambios}"
            )
            if not dry_run:
                dev.orden_fases = nuevo_orden
                dev.invertido = nuevo_inv
                dev.polaridad_ti = nueva_pol
                dev.offsets_angulares = nuevos_offsets
            actualizados += 1
        else:
            logger.debug(
                f"[SIN CAMBIOS] Device id={dev.id} ({dev.device_uid}, medidor_id={dev.medidor_id}) ya sincronizado."
            )
            sin_cambios += 1

    if not dry_run and actualizados > 0:
        session.commit()
        logger.info(f"Commit exitoso: {actualizados} dispositivos actualizados en DB.")

    return total, actualizados, sin_cambios


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill seguro de calibración de TI en tabla devices.")
    parser.add_argument("--dry-run", action="store_true", help="Simula las operaciones sin persistir cambios en DB.")
    parser.add_argument(
        "--yaml",
        type=str,
        default=str(_ROOT / "data" / "organizaciones.yml"),
        help="Ruta al archivo organizaciones.yml.",
    )
    args = parser.parse_args()

    session_gen = get_db_session()
    session = next(session_gen)
    try:
        total, act, sin_c = backfill_dispositivos(session=session, yaml_path=args.yaml, dry_run=args.dry_run)
        modo = "DRY-RUN" if args.dry_run else "REAL"
        print(f"[{modo}] Medidores YAML: {total} | Actualizados: {act} | Sin cambios: {sin_c}")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
