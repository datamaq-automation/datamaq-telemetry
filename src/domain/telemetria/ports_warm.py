"""src/domain/telemetria/ports_warm.py — Puertos de capa Warm / rollups para telemetría (#355)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class RollupTelemetriaPunto:
    """Agregación estadística precalculada en capa Warm (horaria 1h o diaria 1d)."""

    device_id: str
    granularidad: str
    bucket_inicio: datetime
    p_avg_w: float
    p_max_w: float
    kwh_sum: float
    fp_avg: float | None
    muestras: int


class RepositorioWarmRollupPort(ABC):
    """Puerto de persistencia y consulta para la capa Warm de telemetría."""

    @abstractmethod
    def guardar_rollups_idempotente(self, rollups: Sequence[RollupTelemetriaPunto]) -> int:
        """Persiste o recalcula rollups por (device_id, granularidad, bucket_inicio) sin duplicar."""

    @abstractmethod
    def listar_rollups(
        self,
        device_id: str,
        granularidad: str,
        desde: datetime,
        hasta: datetime,
    ) -> list[RollupTelemetriaPunto]:
        """Consulta rollups ordenados cronológicamente dentro del rango [desde, hasta]."""
