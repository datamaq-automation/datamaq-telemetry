"""src/infrastructure/fastapi/asistencia_en_vivo.py — Avisa por `/ws/live` que cambió una conversación (#325).

No usa el reparto de telemetría: ese le manda al superadmin todo evento sin planta. Los clientes conectados están en la
memoria de este proceso: con más de uno, el aviso no les llega a todos (docs/adr-001-no-redis-cache.md).
"""

import asyncio
import json
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from src.domain.asistencia.aviso_en_vivo import CambioConversacion, Espectador, debe_enterarse
from src.infrastructure.fastapi.ws_live import ConnectedClient
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.models import FacilityModel
from src.infrastructure.sqlalchemy.models_asistencia import CasoAsistenciaModel, ConversacionAsistenciaModel

logger = get_logger("asistencia")

TOPICO = "asistencia/conversacion"


class AvisosEnVivo:
    def __init__(self) -> None:
        self._clientes: list[ConnectedClient] = []
        self._loop: asyncio.AbstractEventLoop | None = None

    def conectar(self, clientes: list[ConnectedClient], loop: asyncio.AbstractEventLoop) -> None:
        """`clientes` es la lista viva del servidor, no una copia."""
        self._clientes, self._loop = clientes, loop

    def publicar(self, cambio: CambioConversacion) -> int:
        """Sin texto: la app vuelve a pedir lo que muestra. Se puede llamar desde cualquier hilo."""
        if self._loop is None or self._loop.is_closed():
            return 0
        ahora = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        datos = {"conversacion_id": cambio.conversacion_id, "caso_id": cambio.caso_id}
        mensaje = json.dumps({"topic": TOPICO, "data": datos, "received_at": ahora})
        destinos = [c for c in list(self._clientes) if debe_enterarse(cambio, _espectador(c))]
        for cliente in destinos:
            asyncio.run_coroutine_threadsafe(_enviar(cliente, mensaje), self._loop)
        return len(destinos)


avisos_en_vivo = AvisosEnVivo()


def _espectador(cliente: ConnectedClient) -> Espectador:
    usuario_id = (cliente.claims or {}).get("sub")
    return Espectador(
        usuario_id=str(usuario_id) if usuario_id else None,
        es_superadmin=cliente.es_superadmin,
        organizacion_id=cliente.organizacion_id,
        plantas_permitidas=cliente.plantas_permitidas,
    )


async def _enviar(cliente: ConnectedClient, mensaje: str) -> None:
    try:
        await cliente.websocket.send_text(mensaje)
    except Exception as exc:  # se desconectó recién: al volver, la app pide todo de nuevo
        logger.debug("asistencia_aviso_en_vivo_perdido", error=type(exc).__name__)


def avisar_cambio(db: Session, conversacion_id: str) -> None:
    conversacion = db.get(ConversacionAsistenciaModel, conversacion_id, populate_existing=True)
    if conversacion is None:
        return
    caso = db.get(CasoAsistenciaModel, conversacion.caso_id) if conversacion.caso_id else None
    planta = db.get(FacilityModel, caso.planta_id) if caso else None
    cambio = CambioConversacion(
        conversacion_id=conversacion.id,
        autor_id=conversacion.usuario_id,
        caso_id=conversacion.caso_id,
        planta_id=caso.planta_id if caso else None,
        organizacion_id=planta.organization_id if planta else None,
    )
    db.commit()
    avisos_en_vivo.publicar(cambio)
