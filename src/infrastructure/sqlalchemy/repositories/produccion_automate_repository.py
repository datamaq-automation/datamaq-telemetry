"""src/infrastructure/sqlalchemy/repositories/produccion_automate_repository.py — Contador de producción del Automate (issue #291)."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.automate.entities import LecturaProduccionAutomate
from src.domain.automate.ports import RepositorioProduccionAutomatePort
from src.infrastructure.sqlalchemy.models_automate import ProduccionAutomateModel


class MySQLProduccionAutomateRepository(RepositorioProduccionAutomatePort):
    def __init__(self, db: Session):
        self.db = db

    def guardar(self, lectura: LecturaProduccionAutomate) -> bool:
        existente = (
            self.db.query(ProduccionAutomateModel.id)
            .filter(
                ProduccionAutomateModel.device_id == lectura.dispositivo_id,
                ProduccionAutomateModel.canal == lectura.canal,
                ProduccionAutomateModel.t_utc == lectura.t_utc,
            )
            .first()
        )
        if existente is not None:
            return False
        self.db.add(
            ProduccionAutomateModel(
                device_id=lectura.dispositivo_id,
                canal=lectura.canal,
                t_utc=lectura.t_utc,
                acumulado=lectura.acumulado,
                fuente=lectura.fuente.value,
                hora_confiable=lectura.hora_confiable,
                recibido_en=lectura.recibido_en,
            )
        )
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return False
        return True

    def ultimo_acumulado(self, dispositivo_id: str, canal: int) -> int | None:
        fila = (
            self.db.query(ProduccionAutomateModel.acumulado)
            .filter(ProduccionAutomateModel.device_id == dispositivo_id, ProduccionAutomateModel.canal == canal)
            .order_by(ProduccionAutomateModel.t_utc.desc())
            .first()
        )
        return int(fila[0]) if fila is not None else None
