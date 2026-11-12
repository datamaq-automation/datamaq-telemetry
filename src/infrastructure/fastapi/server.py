"""src/infrastructure/fastapi/server.py."""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import structlog
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.adapters.gateways.in_memory_event_broadcaster import InMemoryEventBroadcaster
from src.application.use_cases.ingesta.resolvedor_dispositivo import ResolvedorDispositivoIngesta
from src.domain.telemetria.exceptions import EstructuraUnifilarInvalidaError
from src.domain.telemetria.services import debe_recibir_evento
from src.domain.telemetria.servicios.alcance_tiempo_real import AlcanceTiempoReal, alcance_de_clientes
from src.domain.telemetria.servicios.limitador_rafaga import normalizar_uid_rafaga
from src.domain.telemetria.servicios.pro15_payload import PREFIJO_PRO15
from src.domain.telemetria.value_objects import MacAddress
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.acceso_oauth import integracion_oauth_vigente_ws
from src.infrastructure.fastapi.auth_cookies import ORIGENES_CORS_CYBERSYN
from src.infrastructure.fastapi.campanas_sosten import loop_campanas_activas as _loop_campanas_activas
from src.infrastructure.fastapi.dependencies import (
    extraer_token,
    get_mqtt_listener,
    get_token_revocation_service,
    global_event_broadcaster,
    global_telemetria_buffer,
    registrar_mqtt_listener,
)
from src.infrastructure.fastapi.duracion_requests import DuracionRequestMiddleware
from src.infrastructure.fastapi.error_handler import manejar_404, manejar_estructura_unifilar_invalida
from src.infrastructure.fastapi.headers_historico import HEADER_DATOS_DESDE, HEADER_POTENCIA_REFERENCIA
from src.infrastructure.fastapi.middleware import (
    NormalizarMcpRutaMiddleware,
    RequestIdMiddleware,
    registrar_guard_solo_lectura,
)
from src.infrastructure.fastapi.planta_ownership import (
    resolver_plantas_permitidas_ws as _resolver_plantas_permitidas_ws,
)
from src.infrastructure.fastapi.renovacion_tiempo_real import marca_renovacion, renovar_modo_tiempo_real_medidores
from src.infrastructure.fastapi.routes.admin_router import router as admin_router
from src.infrastructure.fastapi.routes.alertas_router import router as alertas_router
from src.infrastructure.fastapi.routes.analitica_router import router as analitica_router
from src.infrastructure.fastapi.routes.asistente_router import router as asistente_router
from src.infrastructure.fastapi.routes.audit_router import router as audit_router
from src.infrastructure.fastapi.routes.auth_router import router as auth_router
from src.infrastructure.fastapi.routes.cargas_router import router as cargas_router
from src.infrastructure.fastapi.routes.consumo_mqtt_router import router as consumo_mqtt_router
from src.infrastructure.fastapi.routes.disponibilidad_router import router as disponibilidad_router
from src.infrastructure.fastapi.routes.dispositivos_router import router as dispositivos_router
from src.infrastructure.fastapi.routes.notificador_router import router as notificador_router
from src.infrastructure.fastapi.routes.oauth_router import router as oauth_router
from src.infrastructure.fastapi.routes.organizaciones_router import router as organizaciones_router
from src.infrastructure.fastapi.routes.planes_router import router as planes_router
from src.infrastructure.fastapi.routes.planta_estructura_router import router as planta_estructura_router
from src.infrastructure.fastapi.routes.produccion_router import router as produccion_router
from src.infrastructure.fastapi.routes.sge_router import router as sge_router
from src.infrastructure.fastapi.routes.system_router import router as system_router
from src.infrastructure.fastapi.routes.telemetria_router import router as telemetria_router
from src.infrastructure.fastapi.routes.tokens_mcp_router import router as tokens_mcp_router
from src.infrastructure.fastapi.routes.usuarios_router import router as usuarios_router
from src.infrastructure.fastapi.security_headers import SecurityHeadersMiddleware
from src.infrastructure.fastapi.seguridad_rutas import RateLimit404Middleware, RechazoPathInseguroMiddleware
from src.infrastructure.fastapi.vigencia_sesion import sesion_ws_vigente
from src.infrastructure.fastapi.vigilancia_conectividad import loop_vigilancia_conectividad
from src.infrastructure.paho_mqtt.mqtt_listener import MQTTListener
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import (
    create_tables_if_needed,
    get_session_factory,
    verificar_estado_migraciones,
)
from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository
from tools.mcp.server import mcp as datamaq_mcp

mcp_app = datamaq_mcp.streamable_http_app()

logger = get_logger("server")


@dataclass
class ConnectedClient:
    """Cliente WebSocket conectado a /ws/live, con el contexto de organización de su token.

    `organizacion_id` es None para superadmin (ve todo) o cuando el usuario no tiene
    organización asociada (en ese caso, `es_superadmin` decide si ve algo: ver
    `debe_recibir_evento`). `plantas_permitidas` acota los eventos a un conjunto de plantas;
    None significa sin restricción dentro de su organización.
    """

    websocket: WebSocket
    organizacion_id: str | None
    es_superadmin: bool
    plantas_permitidas: frozenset[str] | None = None
    # Claims del token con el que se conectó (None si AUTH_REQUIRED está apagado). El latido los revalida (#141).
    claims: dict[str, Any] | None = None
    # UIDs de medidores a los que la vista en vivo de este cliente se suscribió explícitamente (#92, D1).
    suscripciones: set[str] = field(default_factory=set)


active_websockets: list[ConnectedClient] = []
async_loop = None

# Código de cierre de aplicación que distingue "token inválido" en /ws/live.
# Se emite tras `accept()` para que el navegador pueda leerlo (evita el 1006 opaco).
WS_CLOSE_TOKEN_INVALIDO = 4401


async def manejar_excepcion_no_mapeada(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or structlog.contextvars.get_contextvars().get("request_id")
    contexto: dict[str, Any] = {
        "tipo": type(exc).__name__,
        "metodo": request.method,
        "ruta": request.url.path,
        "request_id": request_id,
    }
    orig = getattr(exc, "orig", None)
    if orig is not None:
        contexto["db_error"] = str(orig)
    statement = getattr(exc, "statement", None)
    if statement is not None:
        contexto["db_statement"] = str(statement)

    logger.error("excepcion_no_mapeada", exc_info=True, **contexto)
    headers = {"X-Request-ID": request_id} if request_id else None
    return JSONResponse(status_code=500, content={"detail": "error_interno"}, headers=headers)


class WebSocketMetrics:
    def __init__(self) -> None:
        self.total_conexiones: int = 0
        self.total_desconexiones: int = 0
        self.total_broadcasts: int = 0
        self.ultimo_broadcast_en: str | None = None
        self.ultimo_topico: str | None = None
        self.ultimo_payload_bytes: int = 0
        self.total_mensajes_enviados_ok: int = 0
        self.total_mensajes_fallidos: int = 0

    def to_dict(self, clientes_activos: int) -> dict[str, Any]:
        return {
            "clientes_activos": clientes_activos,
            "total_conexiones": self.total_conexiones,
            "total_desconexiones": self.total_desconexiones,
            "total_broadcasts": self.total_broadcasts,
            "ultimo_broadcast_en": self.ultimo_broadcast_en,
            "ultimo_topico": self.ultimo_topico,
            "ultimo_payload_bytes": self.ultimo_payload_bytes,
            "total_mensajes_enviados_ok": self.total_mensajes_enviados_ok,
            "total_mensajes_fallidos": self.total_mensajes_fallidos,
        }


ws_metrics = WebSocketMetrics()


def obtener_metricas_ws() -> dict[str, Any]:
    return ws_metrics.to_dict(len(active_websockets))


def _segmento_mac_del_topico(partes: list[str]) -> str | None:
    """Segmento de la MAC según la familia del tópico.

    Pro15 publica `pro15/{MAC}/{sub}/v1` y `pro15/{MAC}/ka`: la MAC es el segmento 1. El resto de
    familias (`pow/.../{MAC}/{sub}`, `m/wifi/{MAC}/...`) la tienen en el segmento 2. Tomar el 2 para
    Pro15 devolvía el subtópico (`inst`) como MAC y dejaba el evento solo para superadmin.
    """
    if len(partes) < 3:
        return None
    if partes[0] == PREFIJO_PRO15:
        return partes[1]
    return partes[2]


def _resolver_contexto_evento(topico: str) -> tuple[str | None, str | None]:
    """Resuelve (organizacion_id, planta_id) del dispositivo que originó `topico` (formato `.../{mac}/{subtopico}`).

    Usa la caché en memoria de `ResolvedorDispositivoIngesta` (poblada por el worker de ingesta,
    mismo proceso) y solo abre una sesión de DB en el cache-miss de planta->organización.
    Cualquier fallo se trata como (None, None) (fail-closed: solo superadmin la ve).
    """
    try:
        mac_raw = _segmento_mac_del_topico(topico.split("/"))
        if mac_raw is None:
            return None, None
        mac_vo = MacAddress(mac_raw)
        dispositivo = ResolvedorDispositivoIngesta._device_cache.get(mac_vo.valor)
        if dispositivo is None or not dispositivo.planta_id:
            return None, None
        planta_id = dispositivo.planta_id
        if planta_id in ResolvedorDispositivoIngesta._organizacion_cache:
            return ResolvedorDispositivoIngesta._organizacion_cache[planta_id], planta_id

        session_factory = get_session_factory()
        db = session_factory()
        try:
            repo = YamlOrganizacionesRepository()
            org_id = ResolvedorDispositivoIngesta.resolver_organizacion_id(mac_raw, repo)
            return org_id, planta_id
        finally:
            db.close()
    except Exception as exc:
        logger.warning("resolver_contexto_evento_fallido", topico=topico, error=str(exc))
        return None, None


def _resolver_organizacion_evento(topico: str) -> str | None:
    """Resuelve la organizacion_id del dispositivo que originó `topico`."""
    org_id, _ = _resolver_contexto_evento(topico)
    return org_id


def websocket_broadcast_callback(topico: str, datos: dict):
    recibido_en = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    msg = json.dumps({"topic": topico, "data": datos, "received_at": recibido_en})
    msg_bytes = len(msg)

    total_clientes = len(active_websockets)
    if total_clientes == 0:
        logger.info("ws_broadcast_sin_clientes", topico=topico, bytes=msg_bytes)
        ws_metrics.total_broadcasts += 1
        ws_metrics.ultimo_broadcast_en = recibido_en
        ws_metrics.ultimo_topico = topico
        ws_metrics.ultimo_payload_bytes = msg_bytes
        return

    if not async_loop:
        logger.warning("ws_broadcast_sin_loop", topico=topico)
        return

    organizacion_evento, planta_evento = _resolver_contexto_evento(topico)

    enviados_ok = 0
    fallidos = 0
    omitidos_aislamiento = 0
    for cliente in list(active_websockets):
        if not debe_recibir_evento(
            cliente.es_superadmin,
            cliente.organizacion_id,
            organizacion_evento,
            cliente.plantas_permitidas,
            planta_evento,
        ):
            omitidos_aislamiento += 1
            continue
        try:
            asyncio.run_coroutine_threadsafe(cliente.websocket.send_text(msg), async_loop)
            enviados_ok += 1
        except Exception as exc:
            fallidos += 1
            logger.warning("ws_broadcast_error_cliente", error=str(exc), topico=topico)
            if cliente in active_websockets:
                active_websockets.remove(cliente)

    ws_metrics.total_broadcasts += 1
    ws_metrics.ultimo_broadcast_en = recibido_en
    ws_metrics.ultimo_topico = topico
    ws_metrics.ultimo_payload_bytes = msg_bytes
    ws_metrics.total_mensajes_enviados_ok += enviados_ok
    ws_metrics.total_mensajes_fallidos += fallidos

    logger.info(
        "ws_broadcast_despachado",
        topico=topico,
        bytes=msg_bytes,
        clientes_activos=total_clientes,
        enviados_ok=enviados_ok,
        fallidos=fallidos,
        omitidos_aislamiento=omitidos_aislamiento,
    )


def _renovar_modo_tiempo_real_medidores(
    listener: Any,
    clientes_o_alcance: list[ConnectedClient] | AlcanceTiempoReal,
    motivo: str = "heartbeat",
) -> None:
    if isinstance(clientes_o_alcance, AlcanceTiempoReal):
        alcance = clientes_o_alcance
    else:
        alcance = alcance_de_clientes(clientes_o_alcance)
    renovar_modo_tiempo_real_medidores(listener, alcance, motivo=motivo)


async def _revalidar_sesiones_ws(app: FastAPI) -> None:
    """Cierra las conexiones cuya sesión ya no es vigente: cuenta dada de baja, sesión revocada o token vencido
    (Issue #141). El cierre usa 4401, igual que un token inválido al conectar."""
    revocation = get_token_revocation_service()
    for cliente in list(active_websockets):
        if cliente.claims is None:
            continue
        vigente = await asyncio.to_thread(sesion_ws_vigente, app, cliente.claims, revocation)
        if vigente:
            continue
        if cliente in active_websockets:
            active_websockets.remove(cliente)
        logger.warning("ws_sesion_no_vigente_cerrada", organizacion_id=cliente.organizacion_id)
        try:
            await cliente.websocket.close(code=WS_CLOSE_TOKEN_INVALIDO, reason="sesion_no_vigente")
        except Exception:
            pass


async def _ws_heartbeat_loop(app: FastAPI | None = None) -> None:
    """Mantiene activa la conexión a través de Cloudflare o Nginx ante períodos de inactividad
    y renueva el modo de tiempo real en medidores mientras haya clientes WebSocket conectados."""
    while True:
        try:
            await asyncio.sleep(25)
            if active_websockets:
                ahora = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                ping_msg = json.dumps({"topic": "system/heartbeat", "data": {"status": "ok"}, "received_at": ahora})
                for cliente in list(active_websockets):
                    try:
                        await cliente.websocket.send_text(ping_msg)
                    except Exception:
                        if cliente in active_websockets:
                            active_websockets.remove(cliente)

                if app is not None:
                    await _revalidar_sesiones_ws(app)

                # Renovación periódica de sampleo rápido (cada 60 segundos si hay clientes activos)
                ahora_ts = time.time()
                if marca_renovacion.vencida(ahora_ts):
                    marca_renovacion.registrar(ahora_ts)
                    listener = get_mqtt_listener()
                    if listener and listener.esta_conectado():
                        _renovar_modo_tiempo_real_medidores(listener, list(active_websockets))
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning("ws_heartbeat_fallido", error=str(e))


def _iniciar_mqtt_si_habilitado(habilitado: bool, broadcaster: InMemoryEventBroadcaster) -> MQTTListener | None:
    """Arranca el listener MQTT solo si está habilitado. Con False no se crea, registra ni conecta nada."""
    if not habilitado:
        logger.info("mqtt_deshabilitado", motivo="MQTT_HABILITADO=false")
        return None
    listener = MQTTListener(publicador_eventos=broadcaster)
    registrar_mqtt_listener(listener)
    listener.start()
    return listener


@asynccontextmanager
async def lifespan(app: FastAPI):
    global async_loop
    async_loop = asyncio.get_running_loop()

    create_tables_if_needed()
    verificar_estado_migraciones()
    logger.info("tablas_db_verificadas")

    try:
        from src.infrastructure.sqlalchemy.verificador_consistencia import verificar_consistencia_organizaciones

        db_session = get_session_factory()()
        try:
            verificar_consistencia_organizaciones(db_session)
        finally:
            db_session.close()
    except Exception as e:
        logger.warning("verificacion_consistencia_fallida", error=str(e))

    from src.infrastructure.fastapi.startup_verificaciones import ejecutar_verificaciones_yaml

    ejecutar_verificaciones_yaml()

    # Hook up live WebSocket broadcasts
    global_event_broadcaster.suscribir(websocket_broadcast_callback)
    # Buffer en RAM de lecturas en vivo por dispositivo (sobrevive a un F5 del navegador)
    global_event_broadcaster.suscribir(global_telemetria_buffer.agregar)

    # Start MQTT background listener (apagable con MQTT_HABILITADO=false, p. ej. en dev)
    _iniciar_mqtt_si_habilitado(get_settings().MQTT_HABILITADO, global_event_broadcaster)

    # Iniciar heartbeat para Cloudflare / proxies
    heartbeat_task = asyncio.create_task(_ws_heartbeat_loop(app))
    campanas_task = asyncio.create_task(_loop_campanas_activas())
    conectividad_task = asyncio.create_task(loop_vigilancia_conectividad())

    logger.info("servidor_datamaq_listo", websockets_route="/ws/live", docs_route="/docs")

    try:
        async with mcp_app.router.lifespan_context(mcp_app):
            yield
    finally:
        if hasattr(datamaq_mcp, "_session_manager") and datamaq_mcp._session_manager is not None:
            datamaq_mcp._session_manager._has_started = False

    # Clean shutdown
    logger.info("deteniendo_servidor_datamaq")
    for tarea in (heartbeat_task, campanas_task, conectividad_task):
        tarea.cancel()
    for tarea in (heartbeat_task, campanas_task, conectividad_task):
        try:
            await tarea
        except asyncio.CancelledError:
            pass
    listener_mqtt = get_mqtt_listener()
    if listener_mqtt is not None:
        listener_mqtt.stop()
    global_event_broadcaster.desuscribir(websocket_broadcast_callback)
    global_event_broadcaster.desuscribir(global_telemetria_buffer.agregar)


async def _autenticar_cliente_ws(websocket: WebSocket, settings: Settings, client_host: str) -> ConnectedClient | None:
    """Valida el token (si aplica) y arma el `ConnectedClient` con su contexto de organización.

    Devuelve None (y ya cerró la conexión) si el token es inválido/falta con AUTH_REQUIRED activo.
    """
    if not settings.AUTH_REQUIRED:
        return ConnectedClient(websocket=websocket, organizacion_id=None, es_superadmin=True, plantas_permitidas=None)

    cookie_token = websocket.cookies.get(settings.AUTH_COOKIE_NOMBRE)
    auth_header = websocket.headers.get("authorization")
    token = extraer_token(cookie_token, auth_header)
    adicionales = [settings.API_SECRET_KEY_ANTERIOR] if settings.API_SECRET_KEY_ANTERIOR else None
    claims = JwtTokenService(settings.API_SECRET_KEY).verificar(token, adicionales) if token else None
    # Access token OAuth de una integración desconectada (Issue #33): mismo rechazo que un token inválido.
    if claims is not None and not await asyncio.to_thread(integracion_oauth_vigente_ws, websocket.app, claims):
        claims = None
    if claims is None:
        logger.warning("ws_auth_rechazada", client=client_host, razon="token_invalido")
        await websocket.close(code=WS_CLOSE_TOKEN_INVALIDO, reason="token_invalido")
        return None

    es_superadmin = claims.get("rol") == "superadmin"
    organizacion_id = None if es_superadmin else claims.get("org")
    plantas_permitidas: frozenset[str] | None = None
    if not es_superadmin:
        plantas_permitidas = await asyncio.to_thread(_resolver_plantas_permitidas_ws, websocket.app, claims)

    return ConnectedClient(
        websocket=websocket,
        organizacion_id=organizacion_id,
        es_superadmin=es_superadmin,
        plantas_permitidas=plantas_permitidas,
    )


def _registrar_cliente_ws(cliente: ConnectedClient, client_host: str) -> None:
    alcance_previo = alcance_de_clientes(active_websockets)
    active_websockets.append(cliente)
    ws_metrics.total_conexiones += 1
    logger.info(
        "ws_cliente_conectado",
        client=client_host,
        total_activos=len(active_websockets),
        organizacion_id=cliente.organizacion_id,
        es_superadmin=cliente.es_superadmin,
    )
    # Sin esperar al heartbeat si el cliente nuevo ya trae suscripciones que nadie estaba mirando (D1: corte duro).
    alcance_nuevo = alcance_de_clientes([cliente])
    if not alcance_nuevo.vacio and not alcance_previo.cubre(alcance_nuevo):
        listener = get_mqtt_listener()
        if listener and listener.esta_conectado():
            _renovar_modo_tiempo_real_medidores(listener, [cliente], motivo="conexion")
            # Solo si renovó todo lo conectado: correr la marca dejaría sin renovar a los demás más de 120 s.
            if alcance_nuevo.cubre(alcance_previo):
                marca_renovacion.registrar()


async def _bucle_recepcion_ws(websocket: WebSocket, cliente: ConnectedClient | None = None) -> None:
    while True:
        data = await websocket.receive_text()
        if data in ("ping", '{"type":"ping"}'):
            await websocket.send_text(json.dumps({"type": "pong", "timestamp": datetime.now(timezone.utc).isoformat()}))
            continue

        try:
            payload = json.loads(data)
        except Exception:
            continue

        if not isinstance(payload, dict):
            continue

        action = payload.get("action") or payload.get("type")
        if action == "ping":
            await websocket.send_text(json.dumps({"type": "pong", "timestamp": datetime.now(timezone.utc).isoformat()}))
        elif action == "subscribe":
            uids: list[str] = []
            uid_single = payload.get("device_uid")
            if uid_single and isinstance(uid_single, str):
                uids.append(uid_single)
            uids_list = payload.get("device_uids")
            if uids_list and isinstance(uids_list, list):
                uids.extend([u for u in uids_list if isinstance(u, str)])

            uids_norm = {normalizar_uid_rafaga(u) for u in uids if u.strip()}
            if uids_norm and cliente is not None:
                otros_clientes = [c for c in active_websockets if c is not cliente]
                alcance_otros = alcance_de_clientes(otros_clientes)
                nuevos_a_renovar = [u for u in uids_norm if u not in alcance_otros.dispositivos]

                cliente.suscripciones.update(uids_norm)

                if nuevos_a_renovar:
                    listener = get_mqtt_listener()
                    if listener and listener.esta_conectado():
                        _renovar_modo_tiempo_real_medidores(
                            listener,
                            AlcanceTiempoReal(dispositivos=frozenset(nuevos_a_renovar)),
                            motivo="suscripcion",
                        )
        elif action == "unsubscribe":
            if cliente is not None:
                uid_single = payload.get("device_uid")
                if uid_single and isinstance(uid_single, str):
                    cliente.suscripciones.discard(normalizar_uid_rafaga(uid_single))
                elif "device_uids" in payload and isinstance(payload["device_uids"], list):
                    for u in payload["device_uids"]:
                        if isinstance(u, str):
                            cliente.suscripciones.discard(normalizar_uid_rafaga(u))
                else:
                    cliente.suscripciones.clear()


def _desconectar_cliente_ws(cliente: ConnectedClient, client_host: str, evento: str, **detalle: Any) -> None:
    if cliente in active_websockets:
        active_websockets.remove(cliente)
    ws_metrics.total_desconexiones += 1
    log_fn = logger.info if evento == "ws_cliente_desconectado" else logger.warning
    log_fn(evento, client=client_host, total_activos=len(active_websockets), **detalle)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="Datamaq Telemetry Platform API",
        description="Clean Architecture Backend para telemetría de medidores Powermeter",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.API_EXPOSE_DOCS else None,
        redoc_url="/redoc" if settings.API_EXPOSE_DOCS else None,
        openapi_url="/openapi.json" if settings.API_EXPOSE_DOCS else None,
    )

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
    app.add_middleware(RequestIdMiddleware)
    app.add_exception_handler(EstructuraUnifilarInvalidaError, manejar_estructura_unifilar_invalida)
    app.add_exception_handler(Exception, manejar_excepcion_no_mapeada)
    app.add_exception_handler(StarletteHTTPException, manejar_404)

    # Register Routers (asistente aislado según decisions/2026-09-24_bot-conversacional-aislamiento.md)
    routers = (system_router, disponibilidad_router, cargas_router, telemetria_router, consumo_mqtt_router, dispositivos_router, organizaciones_router, planta_estructura_router, planes_router, alertas_router, auth_router, admin_router, audit_router, sge_router, usuarios_router, analitica_router, produccion_router, notificador_router, oauth_router, asistente_router, tokens_mcp_router)  # fmt: skip
    for r in routers:
        app.include_router(r)

    # WebSockets Live Telemetry Stream

    @app.websocket("/ws/live")
    async def websocket_stream(websocket: WebSocket):
        client_host = websocket.client.host if websocket.client else "desconocido"
        await websocket.accept()
        cliente = await _autenticar_cliente_ws(websocket, settings, client_host)
        if cliente is None:
            return
        _registrar_cliente_ws(cliente, client_host)
        try:
            await _bucle_recepcion_ws(websocket, cliente)
        except WebSocketDisconnect as e:
            _desconectar_cliente_ws(cliente, client_host, "ws_cliente_desconectado", code=e.code)
        except Exception as e:
            _desconectar_cliente_ws(cliente, client_host, "ws_cliente_error_conexion", error=str(e))

    # Servidor MCP Streamable HTTP para Claude Desktop / Claude Code / Claude.ai
    app.mount("/mcp", mcp_app)

    return app
