"""src/infrastructure/sqlalchemy/repositories/telemetria_conteos_purga.py.

Conteos SQL de la simulación de purga (datamaq#119). Va en un mixin para que el repositorio
principal, que tiene límite de tamaño, no crezca.
"""

from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from src.infrastructure.sqlalchemy.models import (
    DeviceAlertModel,
    DeviceStatusLogModel,
    TelemetryEnergyModel,
    TelemetryInstantaneousModel,
)


class ConteosPurgaSqlMixin:
    """Cuenta registros que la purga borraría. Requiere `self.db` (sesión SQLAlchemy)."""

    db: Session

    def contar_instantaneas_anteriores_a(self, fecha_limite: datetime) -> int:
        return int(
            self.db.query(func.count(TelemetryInstantaneousModel.id))
            .filter(TelemetryInstantaneousModel.recorded_at < fecha_limite)
            .scalar()
            or 0
        )

    def contar_energias_anteriores_a(self, fecha_limite: datetime) -> int:
        return int(
            self.db.query(func.count(TelemetryEnergyModel.id))
            .filter(TelemetryEnergyModel.recorded_at < fecha_limite)
            .scalar()
            or 0
        )

    def contar_status_logs_anteriores_a(self, fecha_limite: datetime) -> int:
        return int(
            self.db.query(func.count(DeviceStatusLogModel.id))
            .filter(DeviceStatusLogModel.recorded_at < fecha_limite)
            .scalar()
            or 0
        )

    def contar_alertas_resueltas_anteriores_a(self, fecha_limite: datetime) -> int:
        return int(
            self.db.query(func.count(DeviceAlertModel.id))
            .filter(DeviceAlertModel.is_resolved.is_(True), DeviceAlertModel.resolved_at < fecha_limite)
            .scalar()
            or 0
        )

    def purgar_instantaneas_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        ids = [
            row[0]
            for row in self.db.query(TelemetryInstantaneousModel.id)
            .filter(TelemetryInstantaneousModel.recorded_at < fecha_limite)
            .limit(batch_size)
            .all()
        ]
        if not ids:
            return 0
        deleted = (
            self.db.query(TelemetryInstantaneousModel)
            .filter(
                TelemetryInstantaneousModel.id.in_(ids),
                TelemetryInstantaneousModel.recorded_at <= fecha_limite,
            )
            .delete(synchronize_session=False)
        )
        self.db.commit()
        return deleted

    def purgar_energias_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        ids = [
            row[0]
            for row in self.db.query(TelemetryEnergyModel.id)
            .filter(TelemetryEnergyModel.recorded_at < fecha_limite)
            .limit(batch_size)
            .all()
        ]
        if not ids:
            return 0
        deleted = (
            self.db.query(TelemetryEnergyModel)
            .filter(TelemetryEnergyModel.id.in_(ids))
            .delete(synchronize_session=False)
        )
        self.db.commit()
        return deleted

    def purgar_status_logs_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        ids = [
            row[0]
            for row in self.db.query(DeviceStatusLogModel.id)
            .filter(DeviceStatusLogModel.recorded_at < fecha_limite)
            .limit(batch_size)
            .all()
        ]
        if not ids:
            return 0
        deleted = (
            self.db.query(DeviceStatusLogModel)
            .filter(DeviceStatusLogModel.id.in_(ids))
            .delete(synchronize_session=False)
        )
        self.db.commit()
        return deleted

    def purgar_alertas_resueltas_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        ids = [
            row[0]
            for row in self.db.query(DeviceAlertModel.id)
            .filter(DeviceAlertModel.is_resolved.is_(True), DeviceAlertModel.resolved_at < fecha_limite)
            .limit(batch_size)
            .all()
        ]
        if not ids:
            return 0
        deleted = self.db.query(DeviceAlertModel).filter(DeviceAlertModel.id.in_(ids)).delete(synchronize_session=False)
        self.db.commit()
        return deleted
