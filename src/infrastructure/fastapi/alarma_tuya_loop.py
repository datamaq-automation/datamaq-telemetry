"""src/infrastructure/fastapi/alarma_tuya_loop.py — Publicación on/off de la alarma sonora Tuya (#108).

Reemplaza la publicación que hacía cada GET (#98). Un único `MonitorearPotenciaYAlarmaUseCase` vive durante todo el
bucle: su estado de alarma persiste entre ciclos, y cada transición on → off (u off → on) se publica una sola vez. El
`TuyaPublisher` se crea una vez y se desconecta al apagar el proceso (ver `lifespan` en `server.py`).

Supone un solo proceso, como el listener MQTT y la vigilancia de conectividad (`--workers 1`). Se activa solo con
`ALARMA_TUYA_PLANTA_ID` configurado; por defecto está apagado (decisión 2026-10-31).
"""

import asyncio

from src.application.use_cases.monitorear_potencia_y_alarma import MonitorearPotenciaYAlarmaUseCase
from src.infrastructure.fastapi.dependencies import global_telemetria_buffer
from src.infrastructure.settings.config import Settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.tuya.tuya_publisher import TuyaPublisher
from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository

logger = get_logger("alarma_tuya_loop")


def crear_caso_de_uso_alarma(publisher: TuyaPublisher) -> MonitorearPotenciaYAlarmaUseCase:
    """Use case único del bucle, con publicador: es el único que publica comandos on/off."""
    return MonitorearPotenciaYAlarmaUseCase(YamlOrganizacionesRepository(), global_telemetria_buffer, publisher)


def iniciar_alarma_tuya(settings: Settings) -> tuple[asyncio.Task[None] | None, TuyaPublisher | None]:
    """Arranca el bucle si `ALARMA_TUYA_PLANTA_ID` está configurado; si no, no hace nada (apagado por defecto)."""
    if not settings.ALARMA_TUYA_PLANTA_ID:
        return None, None
    publisher = TuyaPublisher()
    tarea = asyncio.create_task(
        loop_alarma_sonora_tuya(
            settings.ALARMA_TUYA_PLANTA_ID,
            settings.ALARMA_TUYA_INTERVALO_S,
            crear_caso_de_uso_alarma(publisher),
        )
    )
    return tarea, publisher


async def detener_alarma_tuya(tarea: asyncio.Task[None] | None, publisher: TuyaPublisher | None) -> None:
    """Cancela el bucle y cierra la conexión MQTT del publicador al apagar el proceso."""
    if tarea is not None:
        tarea.cancel()
        await asyncio.gather(tarea, return_exceptions=True)
    if publisher is not None:
        publisher.desconectar()


async def loop_alarma_sonora_tuya(
    planta_id: str,
    intervalo_s: float,
    caso_de_uso: MonitorearPotenciaYAlarmaUseCase,
) -> None:
    """Evalúa la alarma de la planta cada `intervalo_s` segundos y publica solo en transición."""
    while True:
        try:
            await asyncio.sleep(intervalo_s)
            await caso_de_uso.ejecutar(planta_id)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning("alarma_tuya_ciclo_fallido", planta_id=planta_id, error=str(e))
