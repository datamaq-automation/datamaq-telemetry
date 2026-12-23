"""src/infrastructure/fastapi/acceso_costos.py — Quién ve facturas e importes (Issue #318, decisión 2026-12-23).

Con `COSTOS_BLOQUEADOS_A_OPERADOR` apagado nada cambia. Encendido, hace falta el permiso `costos:leer`:
- las rutas de facturas y costos responden 403 (`requiere_permiso_costos`);
- las respuestas técnicas que incluyen algún importe lo devuelven en null (`VeCostos` + `sin_importes`).

Vale el rol que el usuario tiene hoy en la base, no el del token: un JWT u OAuth emitido antes de un cambio de rol
conserva el rol viejo hasta que vence. Ante la duda (error de base, usuario borrado con token OAuth) se niega.
"""

import re
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

from src.domain.auth.ports import RepositorioUsuariosPort
from src.domain.auth.rbac import POLITICA_COSTOS, evaluar_acceso
from src.domain.auth.services import ROLES_ACCESO_GLOBAL
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.dependencies_auth import get_usuarios_repository
from src.infrastructure.settings.config import get_settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.usuarios_repository import MySQLUsuariosRepository

logger = get_logger("acceso_costos")

MOTIVO_IMPORTE_RESERVADO = "El rol del usuario no incluye la lectura de importes"
_CAMPO_IMPORTE = re.compile(r"(_ars|Ars)$")


def es_campo_de_importe(nombre: str) -> bool:
    return _CAMPO_IMPORTE.search(nombre) is not None


def puede_ver_costos(claims: dict[str, Any], repo_usuarios: RepositorioUsuariosPort | None) -> bool:
    if not get_settings().COSTOS_BLOQUEADOS_A_OPERADOR:
        return True
    rol, organizacion_id = claims.get("rol"), claims.get("org")
    try:
        usuario = repo_usuarios.obtener_por_id(str(claims.get("sub") or "")) if repo_usuarios is not None else None
    except Exception as exc:
        logger.warning("acceso_costos_rol_no_resuelto", error=str(exc))
        return False
    if usuario is not None:
        rol, organizacion_id = usuario.rol, usuario.organizacion_id
    elif claims.get("client_id") is not None:
        return False
    if rol not in ROLES_ACCESO_GLOBAL and not organizacion_id:
        return False
    return evaluar_acceso({"rol": rol}, POLITICA_COSTOS)


def puede_ver_costos_ws(app: FastAPI, claims: dict[str, Any]) -> bool:
    """Igual que `puede_ver_costos`, con una sesión de base de vida corta. Bloqueante: usar `asyncio.to_thread`."""
    if not get_settings().COSTOS_BLOQUEADOS_A_OPERADOR:
        return True
    try:
        generador = app.dependency_overrides.get(get_db_session, get_db_session)()
        try:
            return puede_ver_costos(claims, MySQLUsuariosRepository(next(generador)))
        finally:
            generador.close()
    except Exception as exc:
        logger.warning("ws_acceso_costos_no_resuelto", error=str(exc))
        return False


def consultar_ve_costos(
    claims: Annotated[dict[str, Any], Depends(get_usuario_actual)],
    repo_usuarios: Annotated[RepositorioUsuariosPort, Depends(get_usuarios_repository)],
) -> bool:
    return puede_ver_costos(claims, repo_usuarios)


VeCostos = Annotated[bool, Depends(consultar_ve_costos)]


def requiere_permiso_costos(ve_costos: VeCostos) -> None:
    if not ve_costos:
        raise HTTPException(status_code=403, detail="forbidden")


def sin_importes(valor: Any) -> Any:
    """Copia de `valor` con todo campo `*_ars` o `*Ars` en None, a cualquier profundidad. No modifica el original."""
    if isinstance(valor, BaseModel):
        cambios: dict[str, Any] = {}
        for nombre in type(valor).model_fields:
            actual = getattr(valor, nombre)
            nuevo = None if es_campo_de_importe(nombre) else sin_importes(actual)
            if nuevo is not actual:
                cambios[nombre] = nuevo
        return valor.model_copy(update=cambios) if cambios else valor
    if isinstance(valor, dict):
        return {k: None if es_campo_de_importe(str(k)) else sin_importes(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [sin_importes(v) for v in valor]
    return valor
