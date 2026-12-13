"""src/infrastructure/sqlalchemy/repositories/lecturas_variable_automate_repository.py — Valores de `data/up` (#546)."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.automate.entities import LecturaVariableAutomate
from src.domain.automate.ports import RepositorioLecturasVariableAutomatePort
from src.infrastructure.sqlalchemy.models_automate import LecturaVariableAutomateModel as Modelo

# Instantes anteriores a la ventana que se cargan para conocer el máximo del contador antes de contar (#603): un
# retroceso que dure más que esto antes del inicio se toma como base.
INSTANTES_PREVIOS = 500


def _a_entidad(f: Modelo) -> LecturaVariableAutomate:
    return LecturaVariableAutomate(f.device_id, f.variable_id, f.t_utc, f.valor, f.recibido_en, f.hora_confiable)


class MySQLLecturasVariableAutomateRepository(RepositorioLecturasVariableAutomatePort):
    def __init__(self, db: Session):
        self.db = db

    def guardar(self, lectura: LecturaVariableAutomate) -> bool:
        existente = (
            self.db.query(Modelo.id)
            .filter(
                Modelo.device_id == lectura.dispositivo_id,
                Modelo.variable_id == lectura.variable_id,
                Modelo.t_utc == lectura.t_utc,
                Modelo.valor == lectura.valor,
            )
            .first()
        )
        if existente is not None:
            return False
        self.db.add(
            Modelo(
                device_id=lectura.dispositivo_id,
                variable_id=lectura.variable_id,
                t_utc=lectura.t_utc,
                valor=lectura.valor,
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

    def listar_para_produccion(
        self, dispositivo_id: str, variable_id: int, desde: datetime, hasta: datetime
    ) -> Sequence[LecturaVariableAutomate]:
        de_la_variable = (Modelo.device_id == dispositivo_id, Modelo.variable_id == variable_id)
        anteriores = (
            self.db.query(Modelo.t_utc)
            .filter(*de_la_variable, Modelo.t_utc < desde)
            .distinct()
            .order_by(Modelo.t_utc.desc())
            .limit(INSTANTES_PREVIOS)
            .all()
        )
        inicio = anteriores[-1][0] if anteriores else desde
        filas = (
            self.db.query(Modelo)
            .filter(*de_la_variable, Modelo.t_utc >= inicio, Modelo.t_utc < hasta)
            .order_by(Modelo.t_utc)
            .all()
        )
        return [_a_entidad(f) for f in filas]

    def listar_ultimas(self, dispositivo_id: str, variable_id: int) -> Sequence[LecturaVariableAutomate]:
        de_la_variable = (Modelo.device_id == dispositivo_id, Modelo.variable_id == variable_id)
        instantes = (
            self.db.query(Modelo.t_utc).filter(*de_la_variable).distinct().order_by(Modelo.t_utc.desc()).limit(2).all()
        )
        if not instantes:
            return []
        filas = self.db.query(Modelo).filter(*de_la_variable, Modelo.t_utc >= instantes[-1][0]).all()
        return [_a_entidad(f) for f in filas]
