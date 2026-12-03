"""src/infrastructure/fastapi/renovacion_tiempo_real.py — Renovación de `realtime_sync_mode` para los clientes en vivo.

La usan dos caminos de `server.py`: el heartbeat de WebSocket (periódico) y la suscripción de un cliente.
Bajo D1 y D2 (#92), el alcance está compuesto únicamente por los UIDs a los que los clientes se
suscribieron explícitamente y se hace cumplir el tope de N=2 renovaciones por minuto por medidor.
"""

import json
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from src.adapters.gateways.mqtt_comando_rafaga import MqttComandoRafagaGateway
from src.application.use_cases.renovar_tiempo_real_medidores import RenovarTiempoRealMedidoresUseCase
from src.domain.telemetria.servicios.alcance_tiempo_real import AlcanceTiempoReal, alcance_de_clientes
from src.domain.telemetria.servicios.limitador_rafaga import LimitadorRafagaService, normalizar_uid_rafaga
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_session_factory
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLDispositivosRepository

logger = get_logger("server")

INTERVALO_RENOVACION_S = 60.0
"""Menor que los 120 s de `time_s`, con margen para el tick de 25 s del heartbeat."""


class MarcaRenovacion:
    """Momento de la última renovación de **todo** el alcance conectado.

    Solo la corre el event loop (heartbeat y conexión de WebSocket), así que no necesita lock.
    """

    def __init__(self) -> None:
        self.ultima: float = 0.0

    def vencida(self, ahora_ts: float) -> bool:
        return ahora_ts - self.ultima >= INTERVALO_RENOVACION_S

    def registrar(self, ahora_ts: float | None = None) -> None:
        self.ultima = time.time() if ahora_ts is None else ahora_ts


marca_renovacion = MarcaRenovacion()
limitador_rafaga = LimitadorRafagaService()


def renovar_modo_tiempo_real_medidores(
    listener: Any,
    alcance: AlcanceTiempoReal,
    motivo: str = "heartbeat",
) -> None:
    """Renueva el tiempo real solo de los medidores del alcance. Nunca lanza: un fallo queda en el log."""
    if alcance.vacio:
        return
    try:
        db = get_session_factory()()
        try:
            use_case = RenovarTiempoRealMedidoresUseCase(
                MySQLDispositivosRepository(db),
                MqttComandoRafagaGateway(listener),
                limitador=limitador_rafaga,
            )
            resultado = use_case.ejecutar(alcance, datetime.now(timezone.utc))

            for uid in resultado.uids_limitados:
                logger.info("realtime_renovacion_limitada", uid=uid, device_uid=uid, motivo=motivo)

            logger.info(
                "realtime_mode_auto_renovado",
                total_dispositivos=resultado.renovados,
                omitidos_sin_recepcion_reciente=resultado.omitidos_sin_recepcion_reciente,
                omitidos_por_tope=resultado.omitidos_por_tope,
                dispositivos=sorted(alcance.dispositivos),
                motivo=motivo,
            )
        finally:
            db.close()
    except Exception as e:
        logger.warning("realtime_mode_auto_renovacion_fallida", error=str(e))


async def bucle_recepcion_ws(
    websocket: Any,
    cliente: Any | None = None,
    active_websockets: list[Any] | None = None,
    listener_provider: Callable[[], Any] | None = None,
) -> None:
    """Bucle de escucha de mensajes en conexiones WebSocket en vivo."""
    while True:
        data = await websocket.receive_text()
        if data in ("ping", '{"type":"ping"}'):
            await websocket.send_text(json.dumps({"type": "pong", "timestamp": datetime.now(timezone.utc).isoformat()}))
            continue

        try:
            payload = json.loads(data)
        except (json.JSONDecodeError, TypeError):
            # Mensaje WebSocket que no es JSON válido: se ignora sin cortar la conexión.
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
                cliente.suscripciones.update(uids_norm)

                if active_websockets is not None:
                    otros_clientes = [c for c in active_websockets if c is not cliente]
                    alcance_otros = alcance_de_clientes(otros_clientes)
                    nuevos_a_renovar = [u for u in uids_norm if u not in alcance_otros.dispositivos]
                else:
                    nuevos_a_renovar = list(uids_norm)

                if nuevos_a_renovar and listener_provider is not None:
                    listener = listener_provider()
                    if listener and listener.esta_conectado():
                        renovar_modo_tiempo_real_medidores(
                            listener,
                            AlcanceTiempoReal(dispositivos=frozenset(nuevos_a_renovar)),
                            motivo="suscripcion",
                        )
        elif action == "unsubscribe" and cliente is not None:
            uid_single = payload.get("device_uid")
            if uid_single and isinstance(uid_single, str):
                cliente.suscripciones.discard(normalizar_uid_rafaga(uid_single))
            elif "device_uids" in payload and isinstance(payload["device_uids"], list):
                for u in payload["device_uids"]:
                    if isinstance(u, str):
                        cliente.suscripciones.discard(normalizar_uid_rafaga(u))
            else:
                cliente.suscripciones.clear()
