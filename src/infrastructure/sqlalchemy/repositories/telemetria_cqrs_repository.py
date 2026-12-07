"""src/infrastructure/sqlalchemy/repositories/telemetria_cqrs_repository.py — Implementación CQRS SQLAlchemy (#352)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from src.domain.telemetria.entities import (
    AcumuladoEnergia,
    AlertaDispositivo,
    LecturaInstantanea,
    LogEstadoDispositivo,
)
from src.domain.telemetria.ports_cqrs import (
    LecturaAnaliticaPlana,
    RepositorioTelemetriaEscrituraPort,
    RepositorioTelemetriaLecturaPort,
)
from src.infrastructure.sqlalchemy.models import TelemetryInstantaneousModel
from src.infrastructure.sqlalchemy.repositories.telemetria_repository import MySQLTelemetriaRepository


def _a_decimal_opcional(valor: float | None) -> Decimal | None:
    return Decimal(str(valor)) if valor is not None else None


def _instantanea_a_fila_dict(lectura: LecturaInstantanea) -> dict[str, Any]:
    fila: dict[str, Any] = {
        "device_id": lectura.dispositivo_id,
        "recorded_at": lectura.registrado_en,
        "total_active_power": lectura.potencia_activa_total.vatios if lectura.potencia_activa_total else None,
        "total_reactive_power": lectura.potencia_reactiva_total.var if lectura.potencia_reactiva_total else None,
        "total_apparent_power": lectura.potencia_aparente_total.va if lectura.potencia_aparente_total else None,
        "total_power_factor": lectura.factor_potencia_total.valor if lectura.factor_potencia_total else None,
        "desbalance_tension_porcentaje": lectura.desbalance_tension_porcentaje,
        "current_n": lectura.corriente_neutro_estimada.amperios if lectura.corriente_neutro_estimada else None,
        "voltage_linea_V": lectura.voltage_linea_V,
        "tension_neutro_estimada": lectura.tension_neutro_estimada,
        "thd_v_promedio_porcentaje": _a_decimal_opcional(lectura.thd_v_promedio_porcentaje),
        "thd_i_total_porcentaje": _a_decimal_opcional(lectura.thd_i_total_porcentaje),
    }
    for sufijo, fase in (("r", lectura.fase_r), ("s", lectura.fase_s), ("t", lectura.fase_t)):
        fila[f"voltage_{sufijo}"] = fase.tension.voltios if fase.tension else None
        fila[f"current_{sufijo}"] = fase.corriente.amperios if fase.corriente else None
        fila[f"active_power_{sufijo}"] = fase.potencia_activa.vatios if fase.potencia_activa else None
        fila[f"reactive_power_{sufijo}"] = fase.potencia_reactiva.var if fase.potencia_reactiva else None
        fila[f"apparent_power_{sufijo}"] = fase.potencia_aparente.va if fase.potencia_aparente else None
        fila[f"power_factor_{sufijo}"] = fase.factor_potencia.valor if fase.factor_potencia else None
        fila[f"thd_v_{sufijo}"] = _a_decimal_opcional(fase.thd_v_porcentaje)
        fila[f"thd_i_{sufijo}"] = _a_decimal_opcional(fase.thd_i_porcentaje)
    return fila


class MySQLTelemetriaWriteRepository(RepositorioTelemetriaEscrituraPort):
    """Repositorio Command especializado en ingesta e inserción en lote (*bulk insert*)."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._fachada = MySQLTelemetriaRepository(db)

    def guardar_instantanea(self, lectura: LecturaInstantanea) -> None:
        self._fachada.guardar_instantanea(lectura)

    def guardar_instantaneas_lote(self, lecturas: Sequence[LecturaInstantanea]) -> int:
        if not lecturas:
            return 0
        filas = [_instantanea_a_fila_dict(lectura) for lectura in lecturas]
        if self.db.bind is not None and self.db.bind.dialect.name == "sqlite":
            siguiente_id = (
                self.db.execute(select(func.coalesce(func.max(TelemetryInstantaneousModel.id), 0))).scalar() or 0
            ) + 1
            for idx, fila in enumerate(filas):
                fila.setdefault("id", siguiente_id + idx)
        self.db.execute(insert(TelemetryInstantaneousModel), filas)
        self.db.commit()
        return len(filas)

    def guardar_energia(self, acumulado: AcumuladoEnergia, prioritario: bool = True) -> None:
        self._fachada.guardar_energia(acumulado, prioritario=prioritario)

    def guardar_log_estado(self, log: LogEstadoDispositivo) -> None:
        self._fachada.guardar_log_estado(log)

    def guardar_alerta(self, alerta: AlertaDispositivo) -> None:
        self._fachada.guardar_alerta(alerta)


class MySQLTelemetriaReadRepository(RepositorioTelemetriaLecturaPort):
    """Repositorio Query especializado en proyecciones planas y lecturas analíticas."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._fachada = MySQLTelemetriaRepository(db)

    def listar_serie_plana(
        self,
        dispositivo_id: str,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        limite: int = 1000,
    ) -> list[LecturaAnaliticaPlana]:
        m = TelemetryInstantaneousModel
        stmt = select(
            m.device_id,
            m.recorded_at,
            m.total_active_power,
            m.total_reactive_power,
            m.total_power_factor,
            m.current_r,
            m.current_s,
            m.current_t,
            m.voltage_r,
            m.voltage_s,
            m.voltage_t,
        ).where(m.device_id == dispositivo_id)

        if desde is not None:
            stmt = stmt.where(m.recorded_at >= desde)
        if hasta is not None:
            stmt = stmt.where(m.recorded_at <= hasta)

        stmt = stmt.order_by(m.recorded_at.asc()).limit(limite)
        rows = self.db.execute(stmt).all()
        return [
            LecturaAnaliticaPlana(
                dispositivo_id=str(r.device_id),
                registrado_en=r.recorded_at
                if r.recorded_at.tzinfo is not None
                else r.recorded_at.replace(tzinfo=timezone.utc),
                potencia_activa_total_w=r.total_active_power,
                potencia_reactiva_total_var=r.total_reactive_power,
                factor_potencia_total=r.total_power_factor,
                corriente_r_a=r.current_r,
                corriente_s_a=r.current_s,
                corriente_t_a=r.current_t,
                tension_r_v=r.voltage_r,
                tension_s_v=r.voltage_s,
                tension_t_v=r.voltage_t,
            )
            for r in rows
        ]

    def obtener_ultima_instantanea(self, dispositivo_id: str) -> LecturaInstantanea | None:
        return self._fachada.obtener_ultima_instantanea(dispositivo_id)

    def obtener_potencia_bucketizada(
        self,
        device_ids: list[str],
        desde: datetime,
        hasta: datetime,
        bucket_segundos: int = 300,
    ) -> list[float]:
        return self._fachada.obtener_potencia_bucketizada(device_ids, desde, hasta, bucket_segundos)
