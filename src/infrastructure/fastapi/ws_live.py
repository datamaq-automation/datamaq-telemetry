"""src/infrastructure/fastapi/ws_live.py."""

import asyncio
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, WebSocket

from src.application.use_cases.ingesta.resolvedor_dispositivo import ResolvedorDispositivoIngesta
from src.domain.telemetria.servicios.alcance_tiempo_real import AlcanceTiempoReal, alcance_de_clientes
from src.domain.telemetria.servicios.pro15_payload import PREFIJO_PRO15
from src.domain.telemetria.value_objects import MacAddress
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.acceso_costos import puede_ver_costos_ws
from src.infrastructure.fastapi.acceso_oauth import integracion_oauth_vigente_ws
from src.infrastructure.fastapi.dependencies import (
    extraer_token,
    get_mqtt_listener,
    get_token_revocation_service,
    repo_organizaciones_resuelto,
)
from src.infrastructure.fastapi.planta_ownership import (
    resolver_plantas_permitidas_ws as _resolver_plantas_permitidas_ws,
)
from src.infrastructure.fastapi.renovacion_tiempo_real import (
    bucle_recepcion_ws,
    marca_renovacion,
    renovar_modo_tiempo_real_medidores,
)
from src.infrastructure.fastapi.vigencia_sesion import SesionNoVerificableError, sesion_ws_vigente
from src.infrastructure.fastapi.ws_metrics import ws_metrics
from src.infrastructure.settings.config import Settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_session_factory

logger = get_logger("server")

# Código de cierre de aplicación que distingue "token inválido" en /ws/live.
# Se emite tras `accept()` para que el navegador pueda leerlo (evita el 1006 opaco).
WS_CLOSE_TOKEN_INVALIDO = 4401
# "Try again later" (registro IANA de RFC 6455): la app reconecta sola. Con 4401, en cambio, desloguea al usuario.
WS_CLOSE_REINTENTAR = 1013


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
    # Claims del token con el que se conectó. El latido los revalida (#141); sin ellos cierra la conexión.
    claims: dict[str, Any] | None = None
    # UIDs de medidores a los que la vista en vivo de este cliente se suscribió explícitamente (#92, D1).
    suscripciones: set[str] = field(default_factory=set)
    # False: los eventos le llegan con los importes en null (#318). Se resuelve al conectar y en cada latido.
    ve_costos: bool = True
    # Solo con AUTH_REQUIRED apagado: no hay sesión que revalidar. Es explícito para que olvidar los claims no exceptúe.
    sin_autenticacion: bool = False


def segmento_mac_del_topico(partes: list[str]) -> str | None:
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


def resolver_contexto_evento(topico: str) -> tuple[str | None, str | None]:
    """Resuelve (organizacion_id, planta_id) del dispositivo que originó `topico` (formato `.../{mac}/{subtopico}`).

    Usa la caché en memoria de `ResolvedorDispositivoIngesta` (poblada por el worker de ingesta,
    mismo proceso) y solo abre una sesión de DB en el cache-miss de planta->organización.
    Cualquier fallo se trata como (None, None) (fail-closed: solo superadmin la ve).
    """
    try:
        mac_raw = segmento_mac_del_topico(topico.split("/"))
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
            repo = repo_organizaciones_resuelto(db=db)
            org_id = ResolvedorDispositivoIngesta.resolver_organizacion_id(mac_raw, repo)
            return org_id, planta_id
        finally:
            db.close()
    except Exception as exc:
        logger.warning("resolver_contexto_evento_fallido", topico=topico, error=str(exc))
        return None, None


def resolver_organizacion_evento(topico: str) -> str | None:
    """Resuelve la organizacion_id del dispositivo que originó `topico`."""
    org_id, _ = resolver_contexto_evento(topico)
    return org_id


def renovar_modo_tiempo_real(
    listener: Any,
    clientes_o_alcance: list[ConnectedClient] | AlcanceTiempoReal,
    motivo: str = "heartbeat",
) -> None:
    if isinstance(clientes_o_alcance, AlcanceTiempoReal):
        alcance = clientes_o_alcance
    else:
        alcance = alcance_de_clientes(clientes_o_alcance)
    renovar_modo_tiempo_real_medidores(listener, alcance, motivo=motivo)


async def _actualizar_accesos(app: FastAPI, cliente: ConnectedClient, claims: dict[str, Any]) -> None:
    if not cliente.es_superadmin:
        cliente.plantas_permitidas = await asyncio.to_thread(_resolver_plantas_permitidas_ws, app, claims)
    cliente.ve_costos = await asyncio.to_thread(puede_ver_costos_ws, app, claims)


async def _sesion_rechazada_al_conectar(app: FastAPI, claims: dict[str, Any]) -> bool:
    """Sin esto, una cuenta dada de baja podría reconectar y recibir datos hasta el siguiente latido. Si la base no
    responde deja pasar: las plantas ya quedan vacías por ese mismo error y el latido vuelve a verificar."""
    try:
        return not await asyncio.to_thread(sesion_ws_vigente, app, claims, get_token_revocation_service())
    except SesionNoVerificableError:
        return False


async def revalidar_sesiones_ws(
    app: FastAPI,
    active_websockets: list[ConnectedClient],
    sesion_ws_vigente_fn: Any = None,
) -> None:
    """Cierra las conexiones cuya sesión ya no es vigente: cuenta dada de baja, sesión revocada o token vencido
    (Issue #141). El cierre usa 4401, igual que un token inválido al conectar; si la base no responde, 1013.

    A las que siguen vigentes les actualiza las plantas y el acceso a costos. El rol y la organización no: salen del
    token hasta el próximo inicio de sesión, igual que en HTTP."""
    revocation = get_token_revocation_service()
    verificar_vigencia = sesion_ws_vigente_fn or sesion_ws_vigente
    for cliente in list(active_websockets):
        if cliente.sin_autenticacion:
            continue
        codigo, motivo = WS_CLOSE_TOKEN_INVALIDO, "sesion_no_vigente"
        if cliente.claims is None:
            logger.error("ws_cliente_autenticado_sin_claims", organizacion_id=cliente.organizacion_id)
        else:
            try:
                if await asyncio.to_thread(verificar_vigencia, app, cliente.claims, revocation):
                    await _actualizar_accesos(app, cliente, cliente.claims)
                    continue
            except SesionNoVerificableError:
                codigo, motivo = WS_CLOSE_REINTENTAR, "sesion_no_verificable"
        if cliente in active_websockets:
            active_websockets.remove(cliente)
        logger.warning("ws_sesion_no_vigente_cerrada", organizacion_id=cliente.organizacion_id, motivo=motivo)
        try:
            await cliente.websocket.close(code=codigo, reason=motivo)
        except Exception as exc:
            # El socket puede haberse cerrado ya del lado del cliente.
            logger.debug("ws_cierre_sesion_no_vigente_ignorado", error=str(exc))


async def autenticar_cliente_ws(websocket: WebSocket, settings: Settings, client_host: str) -> ConnectedClient | None:
    """Valida el token (si aplica) y arma el `ConnectedClient` con su contexto de organización.

    Devuelve None (y ya cerró la conexión) si el token es inválido/falta con AUTH_REQUIRED activo.
    """
    if not settings.AUTH_REQUIRED:
        return ConnectedClient(
            websocket=websocket,
            organizacion_id=None,
            es_superadmin=True,
            plantas_permitidas=None,
            sin_autenticacion=True,
        )

    origin = websocket.headers.get("origin")
    if origin and settings.AUTH_REQUIRED:
        from src.infrastructure.fastapi.auth_cookies import (
            ORIGENES_CORS_CYBERSYN,
            obtener_origenes_permitidos,
        )

        permitidos = obtener_origenes_permitidos(settings) | {o.rstrip("/") for o in ORIGENES_CORS_CYBERSYN}
        if settings.APP_ENV != "production":
            permitidos.add("http://localhost:5173")
        origin_norm = origin.strip().rstrip("/")
        if permitidos and origin_norm not in permitidos:
            logger.warning("ws_origin_rechazado", client=client_host, origin=origin)
            await websocket.close(code=1008, reason="origin_no_permitido")
            return None

    cookie_token = websocket.cookies.get(settings.AUTH_COOKIE_NOMBRE)
    auth_header = websocket.headers.get("authorization")
    token = extraer_token(cookie_token, auth_header)
    adicionales = [settings.API_SECRET_KEY_ANTERIOR] if settings.API_SECRET_KEY_ANTERIOR else None
    claims = JwtTokenService(settings.API_SECRET_KEY).verificar(token, adicionales) if token else None
    # Access token OAuth de una integración desconectada (Issue #33): mismo rechazo que un token inválido.
    if claims is not None and not await asyncio.to_thread(integracion_oauth_vigente_ws, websocket.app, claims):
        claims = None
    if claims is not None and await _sesion_rechazada_al_conectar(websocket.app, claims):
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
        claims=claims,
        ve_costos=await asyncio.to_thread(puede_ver_costos_ws, websocket.app, claims),
    )


def registrar_cliente_ws(
    cliente: ConnectedClient,
    client_host: str,
    active_websockets: list[ConnectedClient],
    renovar_fn: Any = None,
    listener_provider: Any = None,
) -> None:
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
        listener = (listener_provider or get_mqtt_listener)()
        if listener and listener.esta_conectado():
            (renovar_fn or renovar_modo_tiempo_real)(listener, [cliente], motivo="conexion")
            # Solo si renovó todo lo conectado: correr la marca dejaría sin renovar a los demás más de 120 s.
            if alcance_nuevo.cubre(alcance_previo):
                marca_renovacion.registrar()


async def recibir_mensajes_ws(
    websocket: WebSocket,
    active_websockets: list[ConnectedClient],
    cliente: ConnectedClient | None = None,
) -> None:
    await bucle_recepcion_ws(
        websocket,
        cliente=cliente,
        active_websockets=active_websockets,
        listener_provider=get_mqtt_listener,
    )


def desconectar_cliente_ws(
    cliente: ConnectedClient,
    client_host: str,
    active_websockets: list[ConnectedClient],
    evento: str,
    **detalle: Any,
) -> None:
    if cliente in active_websockets:
        active_websockets.remove(cliente)
    ws_metrics.total_desconexiones += 1
    log_fn = logger.info if evento == "ws_cliente_desconectado" else logger.warning
    log_fn(evento, client=client_host, total_activos=len(active_websockets), **detalle)
