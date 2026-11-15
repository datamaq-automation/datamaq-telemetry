"""src/infrastructure/fastapi/dependencies_calibracion.py — Dependencias FastAPI para calibración de dispositivos."""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy.orm import Session

from src.infrastructure.sqlalchemy.database import get_db_session


def get_actualizar_calibracion_service(
    db: Annotated[Session, Depends(get_db_session)],
) -> Callable[..., Any]:
    """Inyecta la función de actualización de calibración con la sesión activa de SQLAlchemy."""
    from src.application.services.servicio_auditoria_configuracion import (
        actualizar_calibracion_dispositivo,
    )

    def ejecutar(
        dispositivo_id: str,
        usuario_id: str,
        campos: dict[str, Any],
        motivo: str,
    ) -> Any:
        return actualizar_calibracion_dispositivo(
            db=db,
            dispositivo_id=dispositivo_id,
            usuario_id=usuario_id,
            campos=campos,
            motivo=motivo,
        )

    return ejecutar
