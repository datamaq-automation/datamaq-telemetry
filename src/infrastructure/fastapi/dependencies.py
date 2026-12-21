"""src/infrastructure/fastapi/dependencies.py."""

from typing import Annotated, Any

from fastapi import Cookie, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from src.adapters.gateways.dispositivos_datos_maestros_gateway import DispositivosConDatosMaestrosGateway
from src.adapters.gateways.in_memory_event_broadcaster import InMemoryEventBroadcaster
from src.adapters.gateways.in_memory_telemetria_buffer import InMemoryTelemetriaBuffer
from src.domain.auth.ports import RepositorioTokensMcpPort, RepositorioUsuariosPort
from src.domain.oauth.ports import OAuthRepositoryPort
from src.domain.telemetria.ports import RepositorioDispositivosPort, RepositorioOrganizacionesPort
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.acceso_oauth import integracion_oauth_vigente
from src.infrastructure.fastapi.acceso_pat import resolver_usuario_pat
from src.infrastructure.fastapi.dependencies_auth import (
    get_auditoria_repository,
    get_consultar_auditoria_use_case,
    get_email_service,
    get_jwt_token_service,
    get_oauth_repository,
    get_rate_limiter,
    get_registrar_auditoria_use_case,
    get_restablecer_contrasena_use_case,
    get_solicitar_recuperacion_use_case,
    get_token_revocation_service,
    get_token_service,
    get_tokens_mcp_repository,
    get_usuarios_repository,
)
from src.infrastructure.fastapi.dependencies_cargas_disponibilidad import (
    get_analisis_consumo_use_case,
    get_atribucion_use_case,
    get_caracterizacion_use_case,
    get_cargas_use_case,
    get_disponibilidad_use_case,
    get_exportar_cargas_use_case,
    get_exportar_disponibilidad_use_case,
    get_ingestar_nilm_disponibilidad_use_case,
    get_maquinas_use_case,
)
from src.infrastructure.fastapi.dependencies_telemetria import (
    get_alertas_use_case,
    get_consultar_analitica_planta_use_case,
    get_consultar_nodo_unifilar_use_case,
    get_consumo_mqtt_use_case,
    get_dispositivos_use_case,
    get_exportar_telemetria_use_case,
    get_facturas_distribuidora_repository,
    get_monitorear_potencia_use_case,
    get_parametros_regulatorios_repository,
    get_planes_use_case,
    get_planta_estructura_use_case,
    get_procesar_pregunta_asistente_use_case,
    get_purga_use_case,
    get_recomendar_capacidad_convenida_use_case,
    get_reportar_consumo_periodo_use_case,
    get_repositorio_factory,
    get_repositorio_telemetria,
    get_telemetria_use_case,
)
from src.infrastructure.fastapi.vigencia_sesion import sesion_vigente
from src.infrastructure.paho_mqtt.mqtt_listener import MQTTListener
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.sqlalchemy.database import get_db_session, get_session_factory
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLDispositivosRepository
from src.infrastructure.sqlalchemy.repositories.organizaciones_telemetria_repository import (
    MySQLOrganizacionesTelemetriaRepository,
)
from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository

global_event_broadcaster = InMemoryEventBroadcaster()
global_telemetria_buffer = InMemoryTelemetriaBuffer()
_mqtt_listener_registrado: MQTTListener | None = None


def repo_dispositivos_resuelto(
    db: Session,
    settings: Settings | None = None,
) -> RepositorioDispositivosPort:
    """Repositorio de dispositivos con decorador YAML si TOPOLOGIA_BACKEND='yaml' (#330)."""
    base = MySQLDispositivosRepository(db)
    st = settings or get_settings()
    if st.TOPOLOGIA_BACKEND == "yaml":
        return DispositivosConDatosMaestrosGateway(
            base=base,
            organizaciones=repo_organizaciones_resuelto(db=db, settings=st),
        )
    return base


def repo_organizaciones_resuelto(
    db: Session | None = None,
    settings: Settings | None = None,
) -> RepositorioOrganizacionesPort:
    """Repositorio de organizaciones resuelto dinámicamente según TOPOLOGIA_BACKEND (#330)."""
    st = settings or get_settings()
    if st.TOPOLOGIA_BACKEND == "yaml":
        return YamlOrganizacionesRepository()
    return MySQLOrganizacionesTelemetriaRepository(db if db is not None else get_session_factory())


def get_dispositivos_repository(db: Annotated[Session, Depends(get_db_session)]) -> RepositorioDispositivosPort:
    return repo_dispositivos_resuelto(db)


def registrar_mqtt_listener(listener: MQTTListener) -> None:
    """Registra el listener MQTT activo para que /health consulte su estado."""
    global _mqtt_listener_registrado
    _mqtt_listener_registrado = listener


def get_mqtt_listener() -> MQTTListener | None:
    """Devuelve el listener MQTT registrado, o None si aún no se ha iniciado."""
    return _mqtt_listener_registrado


def get_broadcaster() -> InMemoryEventBroadcaster:
    return global_event_broadcaster


def get_telemetria_buffer() -> InMemoryTelemetriaBuffer:
    return global_telemetria_buffer


def get_settings_dep() -> Settings:
    """Dependencia FastAPI que inyecta la configuración de la aplicación."""
    return get_settings()


def extraer_token(cookie_valor: str | None, authorization: str | None) -> str | None:
    if cookie_valor:
        return cookie_valor
    if authorization and authorization.startswith("Bearer "):
        return authorization.removeprefix("Bearer ").strip()
    return None


def token_valido(cookie_valor: str | None, authorization: str | None, secreto: str, secreto_anterior: str = "") -> bool:
    token = extraer_token(cookie_valor, authorization)
    if token is None:
        return False
    adicionales = [secreto_anterior] if secreto_anterior else None
    return JwtTokenService(secreto).verificar(token, adicionales) is not None


def get_usuario_actual(
    authorization: Annotated[str | None, Header()] = None,
    datamaq_token: Annotated[str | None, Cookie()] = None,
    repo_usuarios: Annotated[RepositorioUsuariosPort | None, Depends(get_usuarios_repository)] = None,
    repo_oauth: Annotated[OAuthRepositoryPort | None, Depends(get_oauth_repository)] = None,
    repo_tokens_mcp: Annotated[RepositorioTokensMcpPort | None, Depends(get_tokens_mcp_repository)] = None,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.AUTH_REQUIRED:
        return {"sub": "anon", "rol": "superadmin"}
    token = extraer_token(datamaq_token, authorization)
    if token is None:
        raise HTTPException(status_code=401, detail="credenciales_invalidas")
    if token.startswith("dmk_live_"):
        return resolver_usuario_pat(token, repo_tokens_mcp, repo_usuarios)
    token_service = JwtTokenService(settings.API_SECRET_KEY)
    adicionales = [settings.API_SECRET_KEY_ANTERIOR] if settings.API_SECRET_KEY_ANTERIOR else None
    claims = token_service.verificar(token, adicionales)
    if claims is None:
        raise HTTPException(status_code=401, detail="credenciales_invalidas")

    # Revocación en memoria y vigencia OAuth (datamaq#127, ISO 27001 A.5.15).
    if not sesion_vigente(claims, repo_usuarios, get_token_revocation_service()) or not integracion_oauth_vigente(
        claims, repo_oauth
    ):
        raise HTTPException(status_code=401, detail="credenciales_invalidas")

    return claims


def requiere_rol_auditor_o_superadmin(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if claims.get("client_id") is not None or claims.get("rol") != "superadmin":
        raise HTTPException(status_code=403, detail="forbidden")
    return claims


def requiere_rol_superadmin(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if claims.get("client_id") is not None or claims.get("rol") != "superadmin":
        raise HTTPException(status_code=403, detail="forbidden")
    return claims


def requiere_rol_admin(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if claims.get("client_id") is not None or claims.get("rol") != "superadmin":
        raise HTTPException(status_code=403, detail="forbidden")
    return claims


def requiere_rol_escritura(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if claims.get("client_id") is not None or claims.get("rol") not in ("superadmin", "operador"):
        raise HTTPException(status_code=403, detail="forbidden")
    return claims


__all__ = [
    "extraer_token",
    "get_alertas_use_case",
    "get_analisis_consumo_use_case",
    "get_atribucion_use_case",
    "get_auditoria_repository",
    "get_broadcaster",
    "get_caracterizacion_use_case",
    "get_cargas_use_case",
    "get_consultar_analitica_planta_use_case",
    "get_consultar_auditoria_use_case",
    "get_consultar_nodo_unifilar_use_case",
    "get_consumo_mqtt_use_case",
    "get_disponibilidad_use_case",
    "get_dispositivos_repository",
    "get_dispositivos_use_case",
    "get_email_service",
    "get_exportar_cargas_use_case",
    "get_exportar_disponibilidad_use_case",
    "get_exportar_telemetria_use_case",
    "get_facturas_distribuidora_repository",
    "get_ingestar_nilm_disponibilidad_use_case",
    "get_jwt_token_service",
    "get_maquinas_use_case",
    "get_monitorear_potencia_use_case",
    "get_mqtt_listener",
    "get_oauth_repository",
    "get_parametros_regulatorios_repository",
    "get_planes_use_case",
    "get_planta_estructura_use_case",
    "get_procesar_pregunta_asistente_use_case",
    "get_purga_use_case",
    "get_rate_limiter",
    "get_recomendar_capacidad_convenida_use_case",
    "get_registrar_auditoria_use_case",
    "get_reportar_consumo_periodo_use_case",
    "get_repositorio_factory",
    "get_repositorio_telemetria",
    "get_restablecer_contrasena_use_case",
    "get_settings_dep",
    "get_solicitar_recuperacion_use_case",
    "get_telemetria_buffer",
    "get_telemetria_use_case",
    "get_token_revocation_service",
    "get_token_service",
    "get_tokens_mcp_repository",
    "get_usuario_actual",
    "get_usuarios_repository",
    "global_event_broadcaster",
    "global_telemetria_buffer",
    "registrar_mqtt_listener",
    "repo_dispositivos_resuelto",
    "repo_organizaciones_resuelto",
    "requiere_rol_admin",
    "requiere_rol_auditor_o_superadmin",
    "requiere_rol_escritura",
    "requiere_rol_superadmin",
    "token_valido",
]
