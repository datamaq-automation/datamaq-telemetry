"""src/infrastructure/sqlalchemy/repositories/asistencia_correo_repository.py — A quién falta avisarle (#325)."""

from datetime import datetime

from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session

from src.domain.asistencia.correo_cliente import RepositorioCorreoClientePort, RespuestaSinLeer
from src.domain.asistencia.value_objects import AutorMensaje
from src.infrastructure.sqlalchemy.models_asistencia import (
    CasoAsistenciaModel,
    ConversacionAsistenciaModel,
    LecturaAsistenciaModel,
    MensajeAsistenciaModel,
)

C, M, K, L = ConversacionAsistenciaModel, MensajeAsistenciaModel, CasoAsistenciaModel, LecturaAsistenciaModel


class MySQLCorreoAsistenciaRepository(RepositorioCorreoClientePort):
    """Compatible con MySQL 8 y SQLite."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def por_avisar(self, desde: datetime, hasta: datetime, limite: int) -> list[RespuestaSinLeer]:
        leido = func.coalesce(L.hasta_mensaje_id, 0)
        consulta = (
            select(C.id, C.caso_id, C.usuario_id, K.planta_id, func.max(M.id))
            .join(K, K.id == C.caso_id)
            .join(M, M.conversacion_id == C.id)
            .outerjoin(L, and_(L.conversacion_id == C.id, L.usuario_id == C.usuario_id))
            .where(
                M.autor == AutorMensaje.DATAMAQ.value,
                M.id > leido,
                # Lo ya avisado sigue sin leer: es la misma tanda.
                func.coalesce(C.correo_mensaje_id, 0) <= leido,
            )
            .group_by(C.id, C.caso_id, C.usuario_id, K.planta_id)
            .having(func.min(M.creado_en) <= hasta, func.max(M.creado_en) >= desde)
            .order_by(func.min(M.id))
            .limit(limite)
        )
        filas = [RespuestaSinLeer(*fila) for fila in self.db.execute(consulta)]
        self.db.commit()
        return filas

    def marcar_avisada(self, respuesta: RespuestaSinLeer) -> None:
        propia = C.id == respuesta.conversacion_id
        self.db.execute(update(C).where(propia).values(correo_mensaje_id=respuesta.hasta_mensaje_id))
        self.db.commit()
