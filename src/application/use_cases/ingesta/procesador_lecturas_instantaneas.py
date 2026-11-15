"""src/application/use_cases/ingesta/procesador_lecturas_instantaneas.py — Lecturas instantáneas con calibración en caché."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from src.application.mappers.payload_telemetria_parser import TelemetriaPayloadParser
from src.application.services.repositorio_configuracion_dispositivo import RepositorioConfiguracionDispositivo
from src.domain.telemetria.entities import Dispositivo, LecturaInstantanea


class ProcesadorLecturasInstantaneas:
    """Resuelve la calibración de fases desde memoria (0 SQL por mensaje) y parsea la lectura."""

    def __init__(self, repo_config: RepositorioConfiguracionDispositivo | None = None) -> None:
        self._repo_config = repo_config

    @property
    def repo_config(self) -> RepositorioConfiguracionDispositivo:
        # Resolución diferida: respeta la instancia global configurada al arrancar el listener.
        return self._repo_config or RepositorioConfiguracionDispositivo.get_instancia_global()

    def procesar(self, payload: dict[str, Any], dispositivo: Dispositivo, recorded_at: datetime) -> LecturaInstantanea:
        config = self.repo_config.obtener_configuracion(dispositivo.device_uid.valor, int(dispositivo.medidor_id))
        return TelemetriaPayloadParser.parsear_instantanea(payload, dispositivo, recorded_at, config=config)
