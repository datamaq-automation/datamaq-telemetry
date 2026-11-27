"""src/infrastructure/fastapi/routes/system_router.py."""

import json
import os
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
from src.infrastructure.fastapi.dependencies import (
    get_mqtt_listener,
    get_purga_use_case,
    get_registrar_auditoria_use_case,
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


@router.get("/health/ready")
@router.head("/health/ready")
def readiness_check(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Sonda de readiness: valida BD, migraciones, datamaq-data y reporta estado de FastMCP.

    Expone `commit` (7 caracteres) del build desplegado, leído de `build_info.json`, para detectar
    divergencia entre `main` y producción sin acceso a la VPS (#26). Es el mismo valor que `/health/build`.

    Nota operativa: La indisponibilidad del servicio FastMCP (`mcp_activo: False`) se expone
    como métrica diagnóstica sin degradar el código HTTP a 503 para preservar la continuidad
    operativa de la ingesta y la API HTTP principal de telemetría.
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
        return {
            "status": "not_ready",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "commit": commit,
            "database_conectada": db_ok,
            "migraciones": migraciones,
            "mqtt_conectado": listener.esta_conectado() if listener else False,
            "mcp_activo": mcp_ok,
            "datamaq_data": data_ok,
            "lag_telemetria": lag_telemetria,
        }

    return {
        "status": "ready",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "commit": commit,
        "database_conectada": db_ok,
        "migraciones": migraciones,
        "mqtt_conectado": listener.esta_conectado() if listener else False,
        "mcp_activo": mcp_ok,
        "datamaq_data": data_ok,
        "lag_telemetria": lag_telemetria,
    }


@router.get("/health")
@router.head("/health")
def health_check(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Chequeo general de salud (compatibilidad con monitores heredados)."""
    return readiness_check(response, settings)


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


@router.get("/health/build", response_model=BuildInfoResponseDTO)
def health_build(settings: Annotated[Settings, Depends(get_settings)]) -> BuildInfoResponseDTO:
    """Retorna información de la versión construida (commit y rama)."""
    info = _leer_build_info(settings.ruta_build_info)
    return BuildInfoResponseDTO(commit=info["commit"], rama=info["rama"])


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
    dto: PurgaSolicitudDTO | None = None,
    request: Request = None,  # type: ignore[assignment]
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
        audit_use_case.ejecutar(  # type: ignore[union-attr]
            construir_auditoria_purga(
                **actor, parametros=parametros, total_registros=None, simulado=False, accion="PURGA_SOLICITADA"
            )
        )
        resultado = use_case.ejecutar(solicitud)
        audit_use_case.ejecutar(  # type: ignore[union-attr]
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
