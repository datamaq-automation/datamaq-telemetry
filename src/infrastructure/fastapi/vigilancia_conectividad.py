"""src/infrastructure/fastapi/vigilancia_conectividad.py — Marca OFFLINE los dispositivos que dejaron de publicar (#19).

`MonitorearSaludDispositivosUseCase` existía desde 2026-09-12 pero nada lo invocaba: ningún medidor pasaba nunca a
OFFLINE (Alfa y Hogar seguían ONLINE horas después de su último dato). Este bucle lo corre cada 60 s dentro del
lifespan de la API.

Supone un solo proceso, como el listener MQTT y `_loop_campanas_activas`: la unit de systemd arranca uvicorn con
`--workers 1`. Con más workers el bucle correría una vez por worker; marcar OFFLINE es idempotente, pero si la alerta
está habilitada podría abrirse por duplicado. La vuelta a ONLINE la hace la ingesta al recibir el próximo mensaje
(`ResolvedorDispositivoIngesta`).
"""

import asyncio
from datetime import datetime, timezone

from src.application.use_cases.enviar_avisos_ti import EnviarAvisosTI
from src.application.use_cases.monitorear_salud_dispositivos import MonitorearSaludDispositivosUseCase
from src.domain.telemetria.ports import NotificadoresFactoryPort
from src.domain.telemetria.value_objects import ReglaAlertaConectividad
from src.infrastructure.auth.mensaje_ti import CorreoAlarmasTI
from src.infrastructure.fastapi.dependencies_asistencia import crear_correo
from src.infrastructure.paho_mqtt.ingesta_sin_escritura import sin_escritura_si
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_session_factory
from src.infrastructure.sqlalchemy.models import FacilityModel
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLDispositivosRepository, MySQLTelemetriaRepository
from src.infrastructure.sqlalchemy.repositories.avisos_corte_repository import MySQLAvisosCorteRepository
from src.infrastructure.sqlalchemy.repositories.avisos_ti_repository import MySQLAvisosTIRepository
from src.infrastructure.sqlalchemy.repositories.transiciones_conectividad_repository import (
    MySQLTransicionesConectividadRepository,
)

logger = get_logger("vigilancia_conectividad")

INTERVALO_VIGILANCIA_S = 60.0


def configurar_notificador_offline(
    settings: Settings,
    notificadores_factory: NotificadoresFactoryPort | None = None,
) -> None:
    """Conecta el notificador de MonitorearSaludDispositivosUseCase con ALERTAS_OFFLINE_DESTINATARIOS."""
    from src.infrastructure.settings.notificadores_factory import ProduccionNotificadoresFactory

    factory = notificadores_factory or ProduccionNotificadoresFactory(settings)
    notificador = factory.notificador_alertas()
    dests = [d.strip() for d in settings.ALERTAS_OFFLINE_DESTINATARIOS.split(",") if d.strip()]
    MonitorearSaludDispositivosUseCase.configurar_notificador(notificador, dests)


def vigilar_conectividad_una_vez(settings: Settings) -> int:
    """Corre el monitor una vez con su propia sesión. Devuelve cuántas alertas abrió (0 con la alerta apagada)."""
    db = get_session_factory()()
    try:
        monitor = MonitorearSaludDispositivosUseCase(
            repo_dispositivos=MySQLDispositivosRepository(db),
            repo_telemetria=MySQLTelemetriaRepository(db),
            logger=logger,
            regla=ReglaAlertaConectividad(
                timeout_segundos=settings.DISPOSITIVO_OFFLINE_TIMEOUT_S,
                segundos_para_alertar=settings.DISPOSITIVO_OFFLINE_ALERTA_TIMEOUT_S,
            ),
            generar_alerta=settings.DISPOSITIVO_OFFLINE_ALERTA_HABILITADA,
            repo_transiciones_automate=sin_escritura_si(
                not settings.INGESTA_PERSISTENCIA_HABILITADA, MySQLTransicionesConectividadRepository(db)
            ),
            repo_avisos=MySQLAvisosCorteRepository(db),
        )
        return len(monitor.ejecutar())
    finally:
        db.close()


def avisar_alarmas_ti_una_vez(settings: Settings) -> None:
    """Correo interno por equipo. Sin poder anotar que salió, no se manda: se repetiría en cada vuelta."""
    destinatarios = [d.strip() for d in settings.ALERTAS_TI_DESTINATARIOS.split(",") if d.strip()]
    if not destinatarios or settings.API_SOLO_LECTURA or not settings.INGESTA_PERSISTENCIA_HABILITADA:
        return
    with get_session_factory()() as db:

        def nombre_planta(planta_id: str) -> str:
            planta = db.get(FacilityModel, planta_id)
            return planta.name if planta else planta_id

        EnviarAvisosTI(
            MySQLAvisosTIRepository(db),
            MySQLDispositivosRepository(db),
            CorreoAlarmasTI(crear_correo(settings), destinatarios, settings.FRONTEND_URL, nombre_planta),
            logger,
        ).ejecutar(datetime.now(timezone.utc))


async def loop_vigilancia_conectividad() -> None:
    while True:
        try:
            await asyncio.sleep(INTERVALO_VIGILANCIA_S)
            await asyncio.to_thread(vigilar_conectividad_una_vez, get_settings())
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning("vigilancia_conectividad_fallida", error=str(e))
        try:
            await asyncio.to_thread(avisar_alarmas_ti_una_vez, get_settings())
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning("aviso_ti_fallido", error=type(e).__name__)
