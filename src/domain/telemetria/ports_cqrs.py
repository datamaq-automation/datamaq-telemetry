"""src/domain/telemetria/ports_cqrs.py — Puertos CQRS segregados para telemetría (#352)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from src.domain.telemetria.entities import (
    AcumuladoEnergia,
    AlertaDispositivo,
    LecturaInstantanea,
    LogEstadoDispositivo,
)


@dataclass(frozen=True)
class LecturaAnaliticaPlana:
    """Proyección plana optimizada (sin hidratación de entidades completas) para consultas analíticas."""

    dispositivo_id: str
    registrado_en: datetime
    potencia_activa_total_w: float | None
    potencia_reactiva_total_var: float | None
    factor_potencia_total: float | None
    corriente_r_a: float | None
    corriente_s_a: float | None
    corriente_t_a: float | None
    tension_r_v: float | None
    tension_s_v: float | None
    tension_t_v: float | None


class RepositorioTelemetriaEscrituraPort(ABC):
    """Puerto Command (CQRS): especializado en ingesta individual y en lote."""

    @abstractmethod
    def guardar_instantanea(self, lectura: LecturaInstantanea) -> None:
        """Inserta una lectura instantánea."""

    @abstractmethod
    def guardar_instantaneas_lote(self, lecturas: Sequence[LecturaInstantanea]) -> int:
        """Inserta un lote de lecturas instantáneas en una única transacción; retorna cantidad insertada."""

    @abstractmethod
    def guardar_energia(self, acumulado: AcumuladoEnergia, prioritario: bool = True) -> None:
        """Persiste un acumulado de energía."""

    @abstractmethod
    def guardar_log_estado(self, log: LogEstadoDispositivo) -> None:
        """Persiste un cambio de estado del dispositivo."""

    @abstractmethod
    def guardar_alerta(self, alerta: AlertaDispositivo) -> None:
        """Persiste una alerta de dispositivo."""


class RepositorioTelemetriaLecturaPort(ABC):
    """Puerto Query (CQRS): especializado en proyecciones planas y series temporales."""

    @abstractmethod
    def listar_serie_plana(
        self,
        dispositivo_id: str,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        limite: int = 1000,
    ) -> list[LecturaAnaliticaPlana]:
        """Retorna una serie temporal proyectada en DTOs planos sin hidratar entidades ORM."""

    @abstractmethod
    def obtener_ultima_instantanea(self, dispositivo_id: str) -> LecturaInstantanea | None:
        """Retorna la última lectura instantánea del dispositivo."""

    @abstractmethod
    def obtener_potencia_bucketizada(
        self,
        device_ids: list[str],
        desde: datetime,
        hasta: datetime,
        bucket_segundos: int = 300,
    ) -> list[float]:
        """Retorna promedios de potencia agrupados por bucket temporal."""
