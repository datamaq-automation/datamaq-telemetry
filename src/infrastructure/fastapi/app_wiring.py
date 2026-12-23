"""src/infrastructure/fastapi/app_wiring.py."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.domain.telemetria.exceptions import EstructuraUnifilarInvalidaError
from src.infrastructure.fastapi.auth_cookies import ORIGENES_CORS_CYBERSYN
from src.infrastructure.fastapi.duracion_requests import DuracionRequestMiddleware
from src.infrastructure.fastapi.error_handler import manejar_404, manejar_estructura_unifilar_invalida
from src.infrastructure.fastapi.headers_historico import HEADER_DATOS_DESDE, HEADER_POTENCIA_REFERENCIA
from src.infrastructure.fastapi.limite_payload import LimitePayloadMiddleware
from src.infrastructure.fastapi.middleware import (
    NormalizarMcpRutaMiddleware,
    RequestIdMiddleware,
    registrar_guard_solo_lectura,
)
from src.infrastructure.fastapi.routes import disponibilidad_router as disp_mod
from src.infrastructure.fastapi.routes.admin_router import router as admin_router
from src.infrastructure.fastapi.routes.alertas_router import router as alertas_router
from src.infrastructure.fastapi.routes.analitica_router import router as analitica_router
from src.infrastructure.fastapi.routes.asistencia_conversaciones_router import (
    router as asistencia_conversaciones_router,
)
from src.infrastructure.fastapi.routes.asistencia_mensajes_router import router as asistencia_mensajes_router
from src.infrastructure.fastapi.routes.asistencia_router import router as asistencia_router
from src.infrastructure.fastapi.routes.asistencia_webhook_router import router as asistencia_webhook_router
from src.infrastructure.fastapi.routes.asistente_router import router as asistente_router
from src.infrastructure.fastapi.routes.audit_router import router as audit_router
from src.infrastructure.fastapi.routes.auth_router import router as auth_router
from src.infrastructure.fastapi.routes.cargas_router import router as cargas_router
from src.infrastructure.fastapi.routes.consumo_mqtt_router import router as consumo_mqtt_router
from src.infrastructure.fastapi.routes.dispositivos_router import router as dispositivos_router
from src.infrastructure.fastapi.routes.facturas_router import router as facturas_router
from src.infrastructure.fastapi.routes.notificador_router import router as notificador_router
from src.infrastructure.fastapi.routes.oauth_router import router as oauth_router
from src.infrastructure.fastapi.routes.organizaciones_router import router as organizaciones_router
from src.infrastructure.fastapi.routes.planes_router import router as planes_router
from src.infrastructure.fastapi.routes.planta_estructura_router import router as planta_estructura_router
from src.infrastructure.fastapi.routes.produccion_router import router as produccion_router
from src.infrastructure.fastapi.routes.sgc_registros_router import router as sgc_registros_router
from src.infrastructure.fastapi.routes.sgc_router import router as sgc_router
from src.infrastructure.fastapi.routes.sge_planes_router import router as sge_planes_router
from src.infrastructure.fastapi.routes.sge_router import router as sge_router
from src.infrastructure.fastapi.routes.system_router import router as system_router
from src.infrastructure.fastapi.routes.telemetria_router import router as telemetria_router
from src.infrastructure.fastapi.routes.tokens_mcp_router import router as tokens_mcp_router
from src.infrastructure.fastapi.routes.usuarios_router import router as usuarios_router
from src.infrastructure.fastapi.security_headers import SecurityHeadersMiddleware
from src.infrastructure.fastapi.seguridad_rutas import RateLimit404Middleware, RechazoPathInseguroMiddleware
from src.infrastructure.settings.config import Settings


def registrar_middlewares_y_handlers(
    app: FastAPI,
    settings: Settings,
    manejador_excepcion_no_mapeada: object,
) -> None:
    """Configura CORS, middlewares de seguridad/observabilidad y manejadores de errores."""
    # Con "*" no se permiten credenciales (la especificación CORS lo prohíbe).
    cors_abierto = (settings.CORS_ORIGINS or "").strip() == "*"
    if cors_abierto and not settings.DEBUG:
        raise ValueError("CORS_ORIGINS no puede ser '*' en producción")
    origins = (
        ["*"]
        if cors_abierto
        else list(
            dict.fromkeys(
                [o.strip() for o in (settings.CORS_ORIGINS or "").split(",") if o.strip()]
                + list(ORIGENES_CORS_CYBERSYN)
            )
        )
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=not cors_abierto,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[HEADER_DATOS_DESDE, HEADER_POTENCIA_REFERENCIA, "X-Request-ID"],
    )
    app.add_middleware(NormalizarMcpRutaMiddleware)
    registrar_guard_solo_lectura(app, settings)
    app.add_middleware(SecurityHeadersMiddleware, settings=settings)
    app.add_middleware(DuracionRequestMiddleware)  # Por dentro de RequestId: ya tiene el request_id.
    app.add_middleware(RateLimit404Middleware, settings=settings)
    app.add_middleware(RechazoPathInseguroMiddleware)
    app.add_middleware(LimitePayloadMiddleware, settings=settings)
    app.add_middleware(RequestIdMiddleware)
    app.add_exception_handler(EstructuraUnifilarInvalidaError, manejar_estructura_unifilar_invalida)
    app.add_exception_handler(Exception, manejador_excepcion_no_mapeada)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, manejar_404)


def registrar_routers(app: FastAPI) -> None:
    """Registra todos los routers HTTP de la aplicación."""
    # Register Routers
    routers = (
        system_router,
        disp_mod.router,
        disp_mod.internal_router,
        cargas_router,
        telemetria_router,
        consumo_mqtt_router,
        dispositivos_router,
        organizaciones_router,
        planta_estructura_router,
        planes_router,
        alertas_router,
        auth_router,
        admin_router,
        audit_router,
        sge_router,
        sge_planes_router,
        sgc_router,
        sgc_registros_router,
        usuarios_router,
        analitica_router,
        produccion_router,
        notificador_router,
        oauth_router,
        asistente_router,
        asistencia_router,
        asistencia_webhook_router,
        asistencia_mensajes_router,
        asistencia_conversaciones_router,
        tokens_mcp_router,
        facturas_router,
    )
    for router in routers:
        app.include_router(router)
