"""src/infrastructure/sqlalchemy/repositories/calibracion_guardada_repository.py — Lo que dejó `/calibracion` (#328)."""

from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.domain.telemetria.servicios.calibracion_medidor import CalibracionGuardada, LectorCalibracionPort
from src.infrastructure.sqlalchemy.models import DeviceModel


class MySQLLectorCalibracion(LectorCalibracionPort):
    def __init__(self, db: Session) -> None:
        self.db = db

    def leer(self, dispositivos: Collection[str]) -> dict[str, CalibracionGuardada]:
        m = DeviceModel
        filas = self.db.execute(select(m.id, m.invertido, m.orden_fases).where(m.id.in_(dispositivos)))
        return {id_: CalibracionGuardada.desde_base(invertido, orden) for id_, invertido, orden in filas}
