"""src/infrastructure/sqlalchemy/repositories/estados_entrada_automate_repository.py — Persistencia de estados del Automate (issue #289)."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.automate.entities import EstadoEntradaAutomate
from src.domain.automate.ports import RepositorioEstadosEntradaAutomatePort
from src.domain.automate.value_objects import FuenteEstadoAutomate
from src.infrastructure.sqlalchemy.models_automate import EstadoEntradaAutomateModel


class MySQLEstadosEntradaAutomateRepository(RepositorioEstadosEntradaAutomatePort):
    def __init__(self, db: Session):
        self.db = db

    def guardar(self, estado: EstadoEntradaAutomate) -> bool:
        existente = (
            self.db.query(EstadoEntradaAutomateModel.id)
            .filter(
                EstadoEntradaAutomateModel.device_id == estado.dispositivo_id,
                EstadoEntradaAutomateModel.canal == estado.canal,
                EstadoEntradaAutomateModel.t_utc == estado.t_utc,
            )
            .first()
        )
        if existente is not None:
            return False
        self.db.add(
            EstadoEntradaAutomateModel(
                device_id=estado.dispositivo_id,
                canal=estado.canal,
                valor=estado.valor,
                t_utc=estado.t_utc,
                fuente=estado.fuente.value,
                seq=estado.seq,
                recibido_en=estado.recibido_en,
                desvio_reloj=estado.desvio_reloj,
                hora_confiable=estado.hora_confiable,
            )
        )
        try:
            self.db.commit()
        except IntegrityError:
            # Carrera con otra escritura del mismo instante: la fila ya existe, no es un error de ingesta.
            self.db.rollback()
            return False
        return True

    def _a_entidad(self, model: EstadoEntradaAutomateModel) -> EstadoEntradaAutomate:
        return EstadoEntradaAutomate(
            dispositivo_id=model.device_id,
            canal=model.canal,
            valor=model.valor,
            t_utc=model.t_utc,
            fuente=FuenteEstadoAutomate(model.fuente),
            recibido_en=model.recibido_en,
            seq=model.seq,
            desvio_reloj=model.desvio_reloj,
            hora_confiable=model.hora_confiable,
        )

    def ultimo_estado(self, dispositivo_id: str, canal: int) -> EstadoEntradaAutomate | None:
        model = (
            self.db.query(EstadoEntradaAutomateModel)
            .filter(EstadoEntradaAutomateModel.device_id == dispositivo_id, EstadoEntradaAutomateModel.canal == canal)
            .order_by(EstadoEntradaAutomateModel.t_utc.desc())
            .first()
        )
        if model is None:
            return None
        return self._a_entidad(model)

    def estado_previo(self, dispositivo_id: str, canal: int, antes_de: datetime) -> EstadoEntradaAutomate | None:
        model = (
            self.db.query(EstadoEntradaAutomateModel)
            .filter(
                EstadoEntradaAutomateModel.device_id == dispositivo_id,
                EstadoEntradaAutomateModel.canal == canal,
                EstadoEntradaAutomateModel.t_utc < antes_de,
            )
            .order_by(EstadoEntradaAutomateModel.t_utc.desc())
            .first()
        )
        if model is None:
            return None
        return self._a_entidad(model)

    def listar_por_ventana(
        self, dispositivo_id: str, canal: int, desde: datetime, hasta: datetime
    ) -> Sequence[EstadoEntradaAutomate]:
        models = (
            self.db.query(EstadoEntradaAutomateModel)
            .filter(
                EstadoEntradaAutomateModel.device_id == dispositivo_id,
                EstadoEntradaAutomateModel.canal == canal,
                EstadoEntradaAutomateModel.t_utc >= desde,
                EstadoEntradaAutomateModel.t_utc <= hasta,
            )
            .order_by(EstadoEntradaAutomateModel.t_utc.asc())
            .all()
        )
        return [self._a_entidad(m) for m in models]
