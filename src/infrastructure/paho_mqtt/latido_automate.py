"""src/infrastructure/paho_mqtt/latido_automate.py — Persistencia del keep-alive del Automate (#537)."""

from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from src.application.use_cases.ingesta.conectividad_automate import registrar_latido_automate
from src.infrastructure.paho_mqtt.ingesta_sin_escritura import sin_escritura_si
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLDispositivosRepository
from src.infrastructure.sqlalchemy.repositories.transiciones_conectividad_repository import (
    MySQLTransicionesConectividadRepository,
)

logger = get_logger("mqtt_listener")


def procesar_latido(session_factory: Callable[[], Session], persistencia_habilitada: bool, topico: str) -> None:
    """Un latido perdido no se reintenta: el siguiente lo reemplaza."""
    try:
        db = session_factory()
        try:
            registrar_latido_automate(
                sin_escritura_si(not persistencia_habilitada, MySQLDispositivosRepository(db)),
                sin_escritura_si(not persistencia_habilitada, MySQLTransicionesConectividadRepository(db)),
                topico,
                datetime.now(timezone.utc),
                logger=logger,
            )
        finally:
            db.close()
    except Exception as e:
        logger.warning("mqtt_latido_no_registrado", topico=topico, error=str(e))
