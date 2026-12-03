"""src/infrastructure/sqlalchemy/services/servicio_auditoria_configuracion.py — Servicio transaccional de auditoría de calibración."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy.orm import Session

from src.application.services.repositorio_configuracion_dispositivo import (
    RepositorioConfiguracionDispositivo,
)
from src.infrastructure.sqlalchemy.models import (
    AuditoriaConfiguracionDispositivoModel,
    DeviceModel,
    ahora_utc,
)

logger = structlog.get_logger(__name__)

CAMPOS_CALIBRACION: tuple[str, ...] = (
    "orden_fases",
    "invertido",
    "polaridad_ti",
    "offsets_angulares",
    "ct_ratio",
)


def _serializar_valor(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return json.dumps(val, sort_keys=True, ensure_ascii=False)
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def _normalizar_valor(campo: str, val: Any) -> Any:
    if val is None:
        return None
    if campo == "invertido":
        return bool(val)
    if campo == "ct_ratio":
        try:
            return Decimal(str(val))
        except Exception:
            return val
    return val


def actualizar_calibracion_dispositivo(
    db: Session,
    dispositivo_id: str,
    usuario_id: str,
    campos: dict[str, Any],
    motivo: str,
) -> DeviceModel:
    """Actualiza de forma atómica y auditada los parámetros de calibración de un dispositivo.

    Valida que el motivo no sea vacío, detecta diferencias respecto al estado actual,
    registra en auditoria_configuracion_dispositivos únicamente los campos modificados
    y aplica los cambios en DeviceModel bajo la misma transacción de base de datos.
    """
    if not motivo or not str(motivo).strip():
        raise ValueError("El motivo es obligatorio y no puede estar vacío.")

    usuario = str(usuario_id).strip() if usuario_id and str(usuario_id).strip() else "SISTEMA"

    dispositivo = db.query(DeviceModel).filter(DeviceModel.id == dispositivo_id).first()
    if dispositivo is None:
        raise ValueError(f"No se encontró el dispositivo con ID '{dispositivo_id}'.")

    diferencias: list[tuple[str, Any, Any]] = []

    for campo in CAMPOS_CALIBRACION:
        if campo not in campos:
            continue
        valor_nuevo = _normalizar_valor(campo, campos[campo])
        valor_anterior = _normalizar_valor(campo, getattr(dispositivo, campo))

        if valor_anterior != valor_nuevo:
            diferencias.append((campo, valor_anterior, valor_nuevo))

    if not diferencias:
        return dispositivo

    try:
        for campo, val_ant, val_nue in diferencias:
            setattr(dispositivo, campo, val_nue)

            registro = AuditoriaConfiguracionDispositivoModel(
                dispositivo_id=dispositivo.id,
                usuario_id=usuario,
                campo_modificado=campo,
                valor_anterior=_serializar_valor(val_ant),
                valor_nuevo=_serializar_valor(val_nue),
                motivo=motivo.strip(),
                creado_en=ahora_utc(),
            )
            db.add(registro)

        db.flush()
        db.commit()
        db.refresh(dispositivo)

        try:
            repo_cache = RepositorioConfiguracionDispositivo.get_instancia_global()
            repo_cache.invalidar(dispositivo.device_uid, getattr(dispositivo, "medidor_id", 0))
        except Exception as exc:
            logger.warning(
                "auditoria_config_invalidar_cache_fallo",
                device_uid=dispositivo.device_uid,
                error=str(exc),
            )

        return dispositivo
    except Exception:
        db.rollback()
        raise
