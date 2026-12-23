"""src/infrastructure/fastapi/server.py."""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

import structlog
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from src.adapters.gateways.in_memory_event_broadcaster import InMemoryEventBroadcaster
from src.domain.telemetria.services import debe_recibir_evento
from src.domain.telemetria.servicios.alcance_tiempo_real import AlcanceTiempoReal
from src.infrastructure.fastapi.acceso_costos import sin_importes
from src.infrastructure.fastapi.alarma_tuya_loop import detener_alarma_tuya, iniciar_alarma_tuya
from src.infrastructure.fastapi.app_wiring import registrar_middlewares_y_handlers, registrar_routers
from src.infrastructure.fastapi.asistencia_en_vivo import avisos_en_vivo
from src.infrastructure.fastapi.asistencia_loop import detener_asistencia, iniciar_asistencia
from src.infrastructure.fastapi.campanas_sosten import loop_campanas_activas as _loop_campanas_activas
from src.infrastructure.fastapi.dependencies import (
    get_mqtt_listener,
    global_event_broadcaster,
    global_telemetria_buffer,
    registrar_mqtt_listener,
)
from src.infrastructure.fastapi.planta_ownership import resolver_plantas_permitidas_ws
from src.infrastructure.fastapi.renovacion_tiempo_real import marca_renovacion
from src.infrastructure.fastapi.vigencia_sesion import sesion_ws_vigente
from src.infrastructure.fastapi.vigilancia_conectividad import (
    configurar_notificador_offline,
    loop_vigilancia_conectividad,
)
from src.infrastructure.fastapi.ws_live import (
    WS_CLOSE_TOKEN_INVALIDO as _WS_CLOSE_TOKEN_INVALIDO,
)
from src.infrastructure.fastapi.ws_live import (
    ConnectedClient,
    autenticar_cliente_ws,
    desconectar_cliente_ws,
    recibir_mensajes_ws,
    registrar_cliente_ws,
    renovar_modo_tiempo_real,
    resolver_contexto_evento,
    resolver_organizacion_evento,
    revalidar_sesiones_ws,
    segmento_mac_del_topico,
)
from src.infrastructure.fastapi.ws_metrics import ws_metrics
from src.infrastructure.paho_mqtt.mqtt_listener import MQTTListener
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import inicializar_base_en_lifespan
from tools.mcp.server import mcp as datamaq_mcp

mcp_app = datamaq_mcp.streamable_http_app()

logger = get_logger("server")

active_websockets: list[ConnectedClient] = []
async_loop = None

WS_CLOSE_TOKEN_INVALIDO = _WS_CLOSE_TOKEN_INVALIDO
_segmento_mac_del_topico = segmento_mac_del_topico
_resolver_contexto_evento = resolver_contexto_evento
_resolver_organizacion_evento = resolver_organizacion_evento
_resolver_plantas_permitidas_ws = resolver_plantas_permitidas_ws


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


def obtener_metricas_ws() -> dict[str, Any]:
    return ws_metrics.to_dict(len(active_websockets))


def websocket_broadcast_callback(topico: str, datos: dict):
    recibido_en = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    msg = json.dumps({"topic": topico, "data": datos, "received_at": recibido_en})
    msg_bytes = len(msg)

    total_clientes = len(active_websockets)
    if total_clientes == 0:
        logger.debug("ws_broadcast_sin_clientes", topico=topico, bytes=msg_bytes)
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
    clientes = list(active_websockets)
    msg_sin_importes = msg
    if any(not cliente.ve_costos for cliente in clientes):
        msg_sin_importes = json.dumps({"topic": topico, "data": sin_importes(datos), "received_at": recibido_en})
    for cliente in clientes:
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
            texto = msg if cliente.ve_costos else msg_sin_importes
            asyncio.run_coroutine_threadsafe(cliente.websocket.send_text(texto), async_loop)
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
    renovar_modo_tiempo_real(listener, clientes_o_alcance, motivo=motivo)


async def _revalidar_sesiones_ws(app: FastAPI) -> None:
    await revalidar_sesiones_ws(app, active_websockets, sesion_ws_vigente_fn=sesion_ws_vigente)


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

    inicializar_base_en_lifespan()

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
    configurar_notificador_offline(get_settings())
    conectividad_task = asyncio.create_task(loop_vigilancia_conectividad())

    alarma_tuya = iniciar_alarma_tuya(get_settings())
    avisos_en_vivo.conectar(active_websockets, async_loop)
    asistencia_task = iniciar_asistencia(get_settings())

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
    await detener_alarma_tuya(*alarma_tuya)
    await detener_asistencia(asistencia_task)
    listener_mqtt = get_mqtt_listener()
    if listener_mqtt is not None:
        listener_mqtt.stop()
    global_event_broadcaster.desuscribir(websocket_broadcast_callback)
    global_event_broadcaster.desuscribir(global_telemetria_buffer.agregar)


async def _autenticar_cliente_ws(websocket: WebSocket, settings: Settings, client_host: str) -> ConnectedClient | None:
    return await autenticar_cliente_ws(websocket, settings, client_host)


def _registrar_cliente_ws(cliente: ConnectedClient, client_host: str) -> None:
    registrar_cliente_ws(
        cliente,
        client_host,
        active_websockets,
        renovar_fn=_renovar_modo_tiempo_real_medidores,
        listener_provider=get_mqtt_listener,
    )


async def _bucle_recepcion_ws(websocket: WebSocket, cliente: ConnectedClient | None = None) -> None:
    await recibir_mensajes_ws(websocket, active_websockets, cliente=cliente)


def _desconectar_cliente_ws(cliente: ConnectedClient, client_host: str, evento: str, **detalle: Any) -> None:
    desconectar_cliente_ws(cliente, client_host, active_websockets, evento, **detalle)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="Datamaq Telemetry Platform API",
        description="Clean Architecture Backend para telemetría de medidores Powermeter",
        version="1.0.0",
        license_info={"name": "AGPL-3.0-or-later", "url": "https://www.gnu.org/licenses/agpl-3.0.html"},
        lifespan=lifespan,
        docs_url="/docs" if settings.API_EXPOSE_DOCS else None,
        redoc_url="/redoc" if settings.API_EXPOSE_DOCS else None,
        openapi_url="/openapi.json" if settings.API_EXPOSE_DOCS else None,
    )

    registrar_middlewares_y_handlers(app, settings, manejar_excepcion_no_mapeada)
    registrar_routers(app)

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
