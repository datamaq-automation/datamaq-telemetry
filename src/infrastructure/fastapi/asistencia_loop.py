"""src/infrastructure/fastapi/asistencia_loop.py — Bucle que lleva y trae los mensajes de Chatwoot (#325).

Corre en un hilo aparte: ni la ingesta ni las respuestas de la API esperan a Chatwoot.
"""

import asyncio
from urllib.parse import urlsplit

from src.application.use_cases.asistencia.gestionar_casos import ahora_utc
from src.infrastructure.asistencia.chatwoot import CanalChatwoot
from src.infrastructure.fastapi.dependencies_asistencia import crear_avisar_respuestas, crear_sincronizador
from src.infrastructure.settings.config import Settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_session_factory
from src.infrastructure.sqlalchemy.repositories.asistencia_enlaces_repository import MySQLEnlacesAsistenciaRepository

logger = get_logger("asistencia")

INTERVALO_S = 30.0  # solo mira la base local: envíos por reintentar y conversaciones abandonadas
INTERVALO_MAXIMO_S = 300.0
POR_VUELTA = 10


class Despertador:
    """Adelanta la próxima vuelta cuando hay algo para llevar o traer."""

    def __init__(self) -> None:
        self._evento: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def preparar(self) -> None:
        self._evento, self._loop = asyncio.Event(), asyncio.get_running_loop()

    def despertar(self) -> None:
        """Desde cualquier hilo. Con el canal apagado no hace nada."""
        if self._evento is not None and self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._evento.set)

    async def esperar(self, segundos: float) -> None:
        if self._evento is None:
            await asyncio.sleep(segundos)
            return
        try:
            await asyncio.wait_for(self._evento.wait(), segundos)
        except TimeoutError:
            pass
        self._evento.clear()


despertador = Despertador()


def crear_canal(settings: Settings) -> CanalChatwoot:
    # Staging y producción comparten la cuenta, y sus usuarios tienen los mismos ids: el entorno los separa.
    return CanalChatwoot(
        url=settings.ASISTENCIA_CHATWOOT_URL,
        bandeja=settings.ASISTENCIA_CHATWOOT_INBOX,
        entorno=urlsplit(settings.FRONTEND_URL).hostname or settings.APP_ENV,
        cuenta=settings.ASISTENCIA_CHATWOOT_CUENTA,
        token_asistente=settings.ASISTENCIA_CHATWOOT_BOT_TOKEN,
    )


def sincronizar_una_vez(settings: Settings, canal: CanalChatwoot) -> bool:
    with get_session_factory()() as db:
        return crear_sincronizador(db, settings, canal, logger).ejecutar(POR_VUELTA)


def avisar_respuestas(settings: Settings) -> None:
    """No depende de Chatwoot: la respuesta ya está en la base."""
    try:
        with get_session_factory()() as db:
            crear_avisar_respuestas(db, settings, logger).ejecutar(ahora_utc(), POR_VUELTA)
    except Exception as exc:  # un fallo del correo no frena los mensajes
        logger.warning("asistencia_correos_fallidos", error=type(exc).__name__)


def _pedir_relectura_inicial() -> None:
    """Lo que se contestó con el servidor apagado no vuelve a llegar por webhook."""
    with get_session_factory()() as db:
        MySQLEnlacesAsistenciaRepository(db).pedir_relectura_de_no_resueltas(ahora_utc())


async def loop_asistencia(settings: Settings, canal: CanalChatwoot) -> None:
    despertador.preparar()
    espera, releer = INTERVALO_S, True
    try:
        while True:
            try:
                if releer:
                    await asyncio.to_thread(_pedir_relectura_inicial)
                    releer = False
                responde = await asyncio.to_thread(sincronizar_una_vez, settings, canal)
            except Exception as exc:  # el bucle no puede morir: los mensajes quedarían sin entregar
                logger.warning("asistencia_bucle_fallido", error=type(exc).__name__)
                responde = False
            await asyncio.to_thread(avisar_respuestas, settings)
            if responde:
                espera = INTERVALO_S
                await despertador.esperar(espera)
            else:  # con Chatwoot caído no se adelanta la vuelta
                await asyncio.sleep(espera)
                espera = min(espera * 2, INTERVALO_MAXIMO_S)
    finally:
        canal.cerrar()


def iniciar_asistencia(settings: Settings) -> asyncio.Task[None] | None:
    """Con el canal apagado, o en una instancia de solo lectura, no hay bucle."""
    if not settings.asistencia_responde or settings.API_SOLO_LECTURA:
        return None
    return asyncio.create_task(loop_asistencia(settings, crear_canal(settings)))


async def detener_asistencia(tarea: asyncio.Task[None] | None) -> None:
    if tarea is not None:
        tarea.cancel()
        await asyncio.gather(tarea, return_exceptions=True)
