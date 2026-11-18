"""src/application/services/servicio_auditoria_configuracion.py — Servicio transaccional de trazabilidad de cambios."""

from __future__ import annotations

from typing import Any

# Tipos desacoplados para cumplir con Clean Architecture (no importar SQLAlchemy en capa application)
Session = Any
DeviceModel = Any


def actualizar_calibracion_dispositivo(
    db: Session,
    dispositivo_id: str,
    usuario_id: str,
    campos: dict[str, Any],
    motivo: str,
) -> DeviceModel:
    """Delegador desacoplado hacia el servicio transaccional de infraestructura."""
    import importlib

    mod = importlib.import_module("src.infrastructure.sqlalchemy.services.servicio_auditoria_configuracion")
    return mod.actualizar_calibracion_dispositivo(
        db=db,
        dispositivo_id=dispositivo_id,
        usuario_id=usuario_id,
        campos=campos,
        motivo=motivo,
    )
