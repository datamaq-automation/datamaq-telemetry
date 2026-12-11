"""src/infrastructure/fastapi/routes/system_router.py."""

import json
import os
import secrets
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from src.application.dtos.build_info_dto import BuildInfoResponseDTO
from src.application.dtos.purga_dto import PurgaResultadoDTO, PurgaSolicitudDTO
from src.application.services.monitor_lag_telemetria import get_monitor_lag_telemetria
from src.application.use_cases.gestionar_auditoria import RegistrarEventoAuditoriaUseCase
from src.application.use_cases.purgar_telemetria import (
    PurgarTelemetriaExpiradaUseCase,
    construir_auditoria_purga,
    validar_cotas_purga,
)
from src.domain.auth.ports import RepositorioTokensMcpPort, RepositorioUsuariosPort
from src.infrastructure.fastapi.acceso_pat import resolver_usuario_pat
from src.infrastructure.fastapi.dependencies import (
    extraer_token,
    get_mqtt_listener,
    get_purga_use_case,
    get_registrar_auditoria_use_case,
    get_tokens_mcp_repository,
    get_usuarios_repository,
    requiere_rol_superadmin,
)
from src.infrastructure.fastapi.error_handler import manejar_error_http
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import (
    verificar_conexion_db,
    verificar_estado_migraciones,
)
from src.infrastructure.yaml.loaders import cargar_organizaciones_completas

router = APIRouter(tags=["Sistema"])
logger = get_logger("system")


def _validar_datamaq_data() -> dict:
    """Valida que la topología esté disponible (≥1 org, ≥1 planta total) (#330)."""
    try:
        if get_settings().TOPOLOGIA_BACKEND == "yaml":
            data_dir = os.path.join(os.path.dirname(__file__), "../../../../data")
            if not os.path.isdir(data_dir):
                return {"valido": False, "razon": "directorio_data_no_existe"}
            organizaciones = cargar_organizaciones_completas(data_dir)
            if not organizaciones:
                return {"valido": False, "razon": "sin_organizaciones"}
            total_plantas = sum(len(org.get("plantas", [])) for org in organizaciones)
            if total_plantas == 0:
                return {"valido": False, "razon": "sin_plantas"}
            return {
                "valido": True,
                "organizaciones": len(organizaciones),
                "plantas_totales": total_plantas,
            }

        from src.infrastructure.sqlalchemy.verificador_consistencia import contar_organizaciones_y_plantas_sql

        count_orgs, count_plantas = contar_organizaciones_y_plantas_sql()
        if count_orgs == 0:
            return {"valido": False, "razon": "sin_organizaciones"}
        if count_plantas == 0:
            return {"valido": False, "razon": "sin_plantas"}
        return {
            "valido": True,
            "organizaciones": count_orgs,
            "plantas_totales": count_plantas,
        }
    except Exception:
        logger.error("error_validacion_datamaq_data", exc_info=True)
        return {"valido": False, "razon": "error_interno_validacion"}


def _verificar_estado_mcp() -> bool:
    """Verifica si el servidor FastMCP está inicializado y operativo."""
    try:
        from tools.mcp.server import mcp as datamaq_mcp

        return datamaq_mcp is not None and hasattr(datamaq_mcp, "_tool_manager")
    except Exception:
        return False


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


@router.get("/health/live")
@router.head("/health/live")
def liveness_check():
    """Sonda de liveness: valida que el proceso está activo."""
    return {
        "status": "alive",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def verificar_observador_autorizado(
    request: Request,
    settings: Settings,
    repo_tokens: RepositorioTokensMcpPort | None = None,
    repo_usuarios: RepositorioUsuariosPort | None = None,
) -> bool:
    """Verifica si la petición cuenta con autorización para ver detalles internos de salud y build.

    Autorizado si:
    1. Incluye header 'X-Observability-Token' coincidente con settings.OBSERVABILITY_TOKEN (no vacío).
    2. Proviene de un usuario autenticado con JWT o PAT válido y vigente.
    """
    # 1. Token dedicado de observabilidad (comparación en tiempo constante)
    if settings.OBSERVABILITY_TOKEN:
        header_obs = request.headers.get("x-observability-token")
        if header_obs and secrets.compare_digest(header_obs, settings.OBSERVABILITY_TOKEN):
            return True

    # 2. Token de usuario autenticado
    auth_header = request.headers.get("authorization")
    cookie_token = request.cookies.get(settings.AUTH_COOKIE_NOMBRE)
    token = extraer_token(cookie_token, auth_header)
    if not token:
        return False

    if token.startswith("dmk_live_"):
        try:
            claims = resolver_usuario_pat(token, repo_tokens, repo_usuarios)
            return bool(claims.get("sub")) and bool(claims.get("scope"))
        except Exception:
            return False

    try:
        from src.infrastructure.auth.jwt_token_service import JwtTokenService

        token_service = JwtTokenService(settings.API_SECRET_KEY)
        adicionales = [settings.API_SECRET_KEY_ANTERIOR] if settings.API_SECRET_KEY_ANTERIOR else None
        claims = token_service.verificar(token, adicionales)
        return claims is not None and bool(claims.get("sub"))
    except Exception:
        return False


@router.get("/health/ready")
@router.head("/health/ready")
def readiness_check(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    repo_tokens: Annotated[RepositorioTokensMcpPort | None, Depends(get_tokens_mcp_repository)] = None,
    repo_usuarios: Annotated[RepositorioUsuariosPort | None, Depends(get_usuarios_repository)] = None,
):
    """Sonda de readiness: valida BD, migraciones, datamaq-data y reporta estado de FastMCP.

    Público / Anónimo: responde status ('ready'/'not_ready') y version semántica ('1.0.0').
    Autorizado (JWT o X-Observability-Token): responde además commit, diagnósticos de BD,
    migraciones, datamaq-data, mqtt y lag de telemetría.
    """
    listener = get_mqtt_listener()
    db_ok = verificar_conexion_db()
    migraciones = verificar_estado_migraciones()
    data_ok = _validar_datamaq_data()
    mcp_ok = _verificar_estado_mcp()
    commit = _leer_build_info(settings.ruta_build_info)["commit"]
    lag_telemetria = get_monitor_lag_telemetria().obtener_resumen_salud()

    esta_listo = db_ok and migraciones.get("sincronizado", False) and data_ok.get("valido", False)
    if not esta_listo:
        response.status_code = 503

    autorizado = verificar_observador_autorizado(request, settings, repo_tokens, repo_usuarios)
    if not autorizado:
        return {
            "status": "ready" if esta_listo else "not_ready",
            "version": "1.0.0",
        }

    return {
        "status": "ready" if esta_listo else "not_ready",
        "version": "1.0.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "commit": commit,
        "database_conectada": db_ok,
        "migraciones": migraciones,
        "mqtt_habilitado": settings.MQTT_HABILITADO,
        "mqtt_conectado": listener.esta_conectado() if listener else False,
        "mcp_activo": mcp_ok,
        "datamaq_data": data_ok,
        "lag_telemetria": lag_telemetria,
    }


@router.get("/health")
@router.head("/health")
def health_check(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    repo_tokens: Annotated[RepositorioTokensMcpPort | None, Depends(get_tokens_mcp_repository)] = None,
    repo_usuarios: Annotated[RepositorioUsuariosPort | None, Depends(get_usuarios_repository)] = None,
):
    """Chequeo general de salud (compatibilidad con monitores heredados)."""
    return readiness_check(request, response, settings, repo_tokens, repo_usuarios)


VALOR_BUILD_DESCONOCIDO = "desconocido"


def _leer_build_info(ruta_archivo: str) -> dict[str, str]:
    """Lee build_info.json de forma segura sin excepciones no controladas."""
    try:
        if not os.path.isfile(ruta_archivo):
            return {"commit": VALOR_BUILD_DESCONOCIDO, "rama": VALOR_BUILD_DESCONOCIDO}
        with open(ruta_archivo, encoding="utf-8") as f:
            datos = json.load(f)
        if not isinstance(datos, dict):
            return {"commit": VALOR_BUILD_DESCONOCIDO, "rama": VALOR_BUILD_DESCONOCIDO}

        commit = datos.get("commit")
        rama = datos.get("rama")

        if not isinstance(commit, str) or not commit.strip():
            commit_str = VALOR_BUILD_DESCONOCIDO
        elif commit.strip() == VALOR_BUILD_DESCONOCIDO:
            commit_str = VALOR_BUILD_DESCONOCIDO
        else:
            commit_str = commit.strip()[:7]

        if not isinstance(rama, str) or not rama.strip():
            rama_str = VALOR_BUILD_DESCONOCIDO
        else:
            rama_str = rama.strip()

        return {"commit": commit_str, "rama": rama_str}
    except Exception:
        return {"commit": VALOR_BUILD_DESCONOCIDO, "rama": VALOR_BUILD_DESCONOCIDO}


@router.get("/health/build", response_model=BuildInfoResponseDTO, response_model_exclude_none=True)
def health_build(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    repo_tokens: Annotated[RepositorioTokensMcpPort | None, Depends(get_tokens_mcp_repository)] = None,
    repo_usuarios: Annotated[RepositorioUsuariosPort | None, Depends(get_usuarios_repository)] = None,
) -> BuildInfoResponseDTO:
    """Retorna información de la versión construida.

    Público / Anónimo: expone version semántica ('1.0.0') y status ('ok').
    Autorizado (JWT o X-Observability-Token): expone además commit y rama, y el enlace al código apunta a ese commit.
    """
    if not verificar_observador_autorizado(request, settings, repo_tokens, repo_usuarios):
        return BuildInfoResponseDTO(version="1.0.0", status="ok", codigo_fuente=settings.CODIGO_FUENTE_URL)

    info = _leer_build_info(settings.ruta_build_info)
    enlace = settings.CODIGO_FUENTE_URL
    if info["commit"] != VALOR_BUILD_DESCONOCIDO:
        enlace = f"{enlace.rstrip('/')}/tree/{info['commit']}"
    return BuildInfoResponseDTO(
        version="1.0.0",
        status="ok",
        codigo_fuente=enlace,
        commit=info["commit"],
        rama=info["rama"],
    )


@router.get("/api/v1/system/ws-status")
def websocket_status(claims: Annotated[dict, Depends(requiere_rol_superadmin)]):
    """Estado y métricas de observabilidad de los WebSockets en vivo."""
    from src.infrastructure.fastapi.server import obtener_metricas_ws

    listener = get_mqtt_listener()
    metricas = obtener_metricas_ws()
    metricas["mqtt_conectado"] = listener.esta_conectado() if listener else False
    return metricas


@router.post("/api/v1/system/purge", response_model=PurgaResultadoDTO)
def trigger_purge(
    claims: Annotated[dict, Depends(requiere_rol_superadmin)],
    use_case: Annotated[PurgarTelemetriaExpiradaUseCase, Depends(get_purga_use_case)],
    audit_use_case: Annotated[RegistrarEventoAuditoriaUseCase | None, Depends(get_registrar_auditoria_use_case)],
    request: Request,
    dto: PurgaSolicitudDTO | None = None,
):
    """Purga de telemetría (datamaq#119). Solo superadmin. Sin `confirmar` simula: cuenta y no borra.
    Cada llamada queda en auditoría con quién, parámetros y cantidades."""
    solicitud = dto or PurgaSolicitudDTO()
    # Fail-closed: un borrado sin auditoría no se ejecuta (datamaq#119).
    if solicitud.confirmar and audit_use_case is None:
        raise HTTPException(status_code=503, detail="auditoria_no_disponible_purga_no_ejecutada")
    try:
        validar_cotas_purga(solicitud, datetime.now(timezone.utc))
        actor = dict(
            actor_usuario_id=str(claims.get("sub") or "") or None,
            actor_email=claims.get("usuario"),
            actor_ip=request.client.host if request is not None and request.client is not None else None,
        )
        parametros = {
            "dias_retencion_override": solicitud.dias_retencion_override,
            "dias_retencion_instantaneas": solicitud.dias_retencion_instantaneas,
            "dias_retencion_energia": solicitud.dias_retencion_energia,
            "corte_hasta": solicitud.corte_hasta,
            "batch_size": solicitud.batch_size,
            "confirmar_retencion_menor": solicitud.confirmar_retencion_menor,
        }
        if not solicitud.confirmar:
            resultado = use_case.simular(solicitud)
            if audit_use_case is not None:
                audit_use_case.ejecutar(
                    construir_auditoria_purga(
                        **actor,
                        parametros=parametros,
                        total_registros=resultado.total_registros_eliminados,
                        simulado=True,
                    )
                )
            return resultado
        # Confirmado: la intención queda registrada ANTES del borrado; si falla, no se borra.
        if audit_use_case is None:
            raise HTTPException(
                status_code=503,
                detail="Auditoría no disponible; la purga confirmada se bloquea por seguridad.",
            )
        audit_use_case.ejecutar(
            construir_auditoria_purga(
                **actor, parametros=parametros, total_registros=None, simulado=False, accion="PURGA_SOLICITADA"
            )
        )
        resultado = use_case.ejecutar(solicitud)
        audit_use_case.ejecutar(
            construir_auditoria_purga(
                **actor,
                parametros=parametros,
                total_registros=resultado.total_registros_eliminados,
                simulado=False,
                accion="PURGA_EJECUTADA",
            )
        )
        return resultado
    except Exception as e:
        manejar_error_http(e)
