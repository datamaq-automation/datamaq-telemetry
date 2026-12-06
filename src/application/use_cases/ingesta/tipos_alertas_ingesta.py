"""src/application/use_cases/ingesta/tipos_alertas_ingesta.py — Objetos de contexto para procesamiento de alertas en ingesta."""

from dataclasses import dataclass
from datetime import datetime

from src.domain.telemetria.entities import AlertaDispositivo
from src.domain.telemetria.ports import LoggerPort, PublicadorEventosPort, RepositorioTelemetriaPort


@dataclass(frozen=True)
class ContextoAutoResolucionAlertas:
    """Dependencias e identidad de lectura para auto-resolución de alertas normalizadas."""

    dispositivo_id: str
    mac_raw: str
    recorded_at: datetime
    repo: RepositorioTelemetriaPort
    pub: PublicadorEventosPort | None
    log: LoggerPort | None


@dataclass(frozen=True)
class AlertasEvaluadasIngesta:
    """Agrupa las alertas crudas evaluadas en una lectura de ingesta antes de su auto-resolución."""

    tension: AlertaDispositivo | None
    desbalance: tuple[AlertaDispositivo | None, AlertaDispositivo | None]
    ti: tuple[list[AlertaDispositivo], list[AlertaDispositivo], list[AlertaDispositivo], list[AlertaDispositivo]]
    fp: tuple[AlertaDispositivo | None, AlertaDispositivo | None]
    thd: list[AlertaDispositivo]
    potencia_neg: AlertaDispositivo | None
