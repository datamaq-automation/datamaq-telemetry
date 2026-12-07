"""src/infrastructure/sqlalchemy/repositories/telemetria_warm_repository.py — Repositorio Warm (#355)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.domain.telemetria.ports_cqrs import LecturaAnaliticaPlana
from src.domain.telemetria.ports_warm import RepositorioWarmRollupPort, RollupTelemetriaPunto
from src.domain.telemetria.servicios.rollup_telemetria import RollupTelemetriaService
from src.infrastructure.sqlalchemy.models import ahora_utc
from src.infrastructure.sqlalchemy.models_warm import TelemetryWarmRollupModel
from src.infrastructure.sqlalchemy.repositories.telemetria_cqrs_repository import MySQLTelemetriaReadRepository


class MySQLTelemetriaWarmRepository(RepositorioWarmRollupPort):
    """Repositorio de capa Warm con upsert idempotente por ventana y enrutamiento transparente."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._reader = MySQLTelemetriaReadRepository(db)

    def guardar_rollups_idempotente(self, rollups: Sequence[RollupTelemetriaPunto]) -> int:
        if not rollups:
            return 0
        for punto in rollups:
            self.db.execute(
                delete(TelemetryWarmRollupModel).where(
                    TelemetryWarmRollupModel.device_id == punto.device_id,
                    TelemetryWarmRollupModel.granularidad == punto.granularidad,
                    TelemetryWarmRollupModel.bucket_inicio == punto.bucket_inicio,
                )
            )
            self.db.add(
                TelemetryWarmRollupModel(
                    device_id=punto.device_id,
                    granularidad=punto.granularidad,
                    bucket_inicio=punto.bucket_inicio,
                    p_avg_w=punto.p_avg_w,
                    p_max_w=punto.p_max_w,
                    kwh_sum=punto.kwh_sum,
                    fp_avg=punto.fp_avg,
                    muestras=punto.muestras,
                    actualizado_en=ahora_utc(),
                )
            )
        self.db.commit()
        return len(rollups)

    def listar_rollups(
        self,
        device_id: str,
        granularidad: str,
        desde: datetime,
        hasta: datetime,
    ) -> list[RollupTelemetriaPunto]:
        stmt = (
            select(TelemetryWarmRollupModel)
            .where(
                TelemetryWarmRollupModel.device_id == device_id,
                TelemetryWarmRollupModel.granularidad == granularidad,
                TelemetryWarmRollupModel.bucket_inicio >= desde,
                TelemetryWarmRollupModel.bucket_inicio <= hasta,
            )
            .order_by(TelemetryWarmRollupModel.bucket_inicio.asc())
        )
        rows = self.db.execute(stmt).scalars().all()
        return [
            RollupTelemetriaPunto(
                device_id=r.device_id,
                granularidad=r.granularidad,
                bucket_inicio=r.bucket_inicio
                if r.bucket_inicio.tzinfo is not None
                else r.bucket_inicio.replace(tzinfo=timezone.utc),
                p_avg_w=r.p_avg_w,
                p_max_w=r.p_max_w,
                kwh_sum=r.kwh_sum,
                fp_avg=r.fp_avg,
                muestras=r.muestras,
            )
            for r in rows
        ]

    def ejecutar_rollup_dispositivo(
        self,
        device_id: str,
        desde: datetime,
        hasta: datetime,
        granularidad: str = "1h",
        limite: int = 100000,
    ) -> int:
        lecturas = self._reader.listar_serie_plana(device_id, desde=desde, hasta=hasta, limite=limite)
        rollups = RollupTelemetriaService.agregar_lecturas_a_rollups(lecturas, granularidad=granularidad)
        return self.guardar_rollups_idempotente(rollups)

    def consultar_serie_enrutada(
        self,
        device_id: str,
        desde: datetime,
        hasta: datetime,
        *,
        ahora: datetime | None = None,
        limite_hot: int = 5000,
    ) -> tuple[str, list[LecturaAnaliticaPlana] | list[RollupTelemetriaPunto]]:
        """Enruta automáticamente entre capa HOT (raw) y WARM ('1h' / '1d') según ventana."""
        capa = RollupTelemetriaService.seleccionar_capa_lectura(desde, hasta, ahora=ahora)
        if capa == "HOT":
            return capa, self._reader.listar_serie_plana(device_id, desde=desde, hasta=hasta, limite=limite_hot)
        granularidad = "1h" if capa == "WARM_1H" else "1d"
        return capa, self.listar_rollups(device_id, granularidad, desde=desde, hasta=hasta)
