"""src/infrastructure/fastapi/auditoria_superadmin.py."""

from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from src.application.dtos.audit_dto import RegistrarAuditLogDTO
from src.application.use_cases.gestionar_auditoria import RegistrarEventoAuditoriaUseCase
from src.infrastructure.fastapi.ip_cliente import extraer_ip_cliente
from src.infrastructure.settings.config import get_settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_session_factory
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLAuditoriaRepository

logger = get_logger("auditoria_superadmin")


def auditar_lectura_superadmin(
    claims: dict[str, Any] | None,
    organizacion_id: str | None,
    recurso_tipo: str,
    recurso_id: str | None = None,
    *,
    request: Request | None = None,
    db: Session | None = None,
    detalle: dict[str, Any] | None = None,
) -> None:
    """Registra en `audit_logs` las lecturas de un superadmin sobre datos de una organización cliente."""
    if not get_settings().AUTH_REQUIRED:
        return
    if claims is None or claims.get("rol") != "superadmin":
        return
    if not organizacion_id or not organizacion_id.strip():
        return
    if request is not None and request.method.upper() not in ("GET", "HEAD"):
        return

    payload_metadatos: dict[str, Any] = {"organizacion_id": organizacion_id, **dict(detalle or {})}
    if request is not None:
        payload_metadatos.setdefault("ruta", request.url.path)
        payload_metadatos.setdefault("metodo", request.method.upper())

    dto = RegistrarAuditLogDTO(
        categoria="SISTEMA",
        accion="LECTURA_SUPERADMIN_ORGANIZACION",
        resultado="EXITO",
        actor_usuario_id=str(claims.get("sub") or "") or None,
        actor_email=claims.get("email"),
        actor_ip=extraer_ip_cliente(request) if request is not None else None,
        actor_user_agent=request.headers.get("user-agent") if request is not None else None,
        recurso_tipo=recurso_tipo,
        recurso_id=recurso_id,
        metadatos=payload_metadatos,
    )

    session_propia: Session | None = None
    try:
        session = db
        if session is None:
            session_propia = get_session_factory()()
            session = session_propia
        RegistrarEventoAuditoriaUseCase(MySQLAuditoriaRepository(session)).ejecutar(dto)
    except Exception as exc:
        logger.warning(
            "auditoria_lectura_superadmin_fallida",
            organizacion_id=organizacion_id,
            recurso_tipo=recurso_tipo,
            error=str(exc),
        )
    finally:
        if session_propia is not None:
            session_propia.close()
