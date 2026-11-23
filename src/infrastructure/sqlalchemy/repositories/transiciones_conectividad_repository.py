"""src/infrastructure/sqlalchemy/repositories/transiciones_conectividad_repository.py — Persistencia de transiciones de conectividad del Automate (issue #292, Punto G)."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.automate.entities import TransicionConectividadAutomate
from src.domain.automate.ports import RepositorioTransicionesConectividadPort
from src.domain.automate.value_objects import OrigenTransicionConectividad
from src.domain.telemetria.value_objects import EstadoDispositivo
from src.infrastructure.sqlalchemy.models_automate import TransicionConectividadAutomateModel


class MySQLTransicionesConectividadRepository(RepositorioTransicionesConectividadPort):
    def __init__(self, db: Session):
        self.db = db

    def _a_entidad(self, model: TransicionConectividadAutomateModel) -> TransicionConectividadAutomate:
        return TransicionConectividadAutomate(
            dispositivo_id=model.device_id,
            estado=EstadoDispositivo(model.estado),
            t_utc=model.t_utc,
            origen=OrigenTransicionConectividad(model.origen),
        )

    def guardar(self, transicion: TransicionConectividadAutomate) -> bool:
        existente = (
            self.db.query(TransicionConectividadAutomateModel.id)
            .filter(
                TransicionConectividadAutomateModel.device_id == transicion.dispositivo_id,
                TransicionConectividadAutomateModel.t_utc == transicion.t_utc,
            )
            .first()
        )
        if existente is not None:
            return False

        self.db.add(
            TransicionConectividadAutomateModel(
                device_id=transicion.dispositivo_id,
                estado=transicion.estado.value,
                t_utc=transicion.t_utc,
                origen=transicion.origen.value,
            )
        )
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return False
        return True

    def ultima_transicion(self, dispositivo_id: str) -> TransicionConectividadAutomate | None:
        model = (
            self.db.query(TransicionConectividadAutomateModel)
            .filter(TransicionConectividadAutomateModel.device_id == dispositivo_id)
            .order_by(TransicionConectividadAutomateModel.t_utc.desc())
            .first()
        )
        if model is None:
            return None
        return self._a_entidad(model)

    def transicion_previa(self, dispositivo_id: str, antes_de: datetime) -> TransicionConectividadAutomate | None:
        model = (
            self.db.query(TransicionConectividadAutomateModel)
            .filter(
                TransicionConectividadAutomateModel.device_id == dispositivo_id,
                TransicionConectividadAutomateModel.t_utc < antes_de,
            )
            .order_by(TransicionConectividadAutomateModel.t_utc.desc())
            .first()
        )
        if model is None:
            return None
        return self._a_entidad(model)

    def listar_por_ventana(
        self, dispositivo_id: str, desde: datetime, hasta: datetime
    ) -> Sequence[TransicionConectividadAutomate]:
        models = (
            self.db.query(TransicionConectividadAutomateModel)
            .filter(
                TransicionConectividadAutomateModel.device_id == dispositivo_id,
                TransicionConectividadAutomateModel.t_utc >= desde,
                TransicionConectividadAutomateModel.t_utc <= hasta,
            )
            .order_by(TransicionConectividadAutomateModel.t_utc.asc())
            .all()
        )
        return [self._a_entidad(m) for m in models]
