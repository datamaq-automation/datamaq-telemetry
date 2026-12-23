"""src/infrastructure/sqlalchemy/repositories/avisos_corte_repository.py — Correos de corte pendientes (#322)."""

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from src.domain.telemetria.entities import AlertaDispositivo
from src.domain.telemetria.ports_avisos import RepositorioAvisosCortePort
from src.domain.telemetria.value_objects import EstadoAvisoCorte
from src.infrastructure.sqlalchemy.models import DeviceAlertModel
from src.infrastructure.sqlalchemy.repositories.telemetria_mappers import alerta_to_entity

_DE_VUELTA = (EstadoAvisoCorte.VUELTA_PENDIENTE.value, EstadoAvisoCorte.CORTE_Y_VUELTA_PENDIENTE.value)


class MySQLAvisosCorteRepository(RepositorioAvisosCortePort):
    def __init__(self, db: Session) -> None:
        self.db = db

    def listar_pendientes(self, limite: int = 50) -> list[AlertaDispositivo]:
        m = DeviceAlertModel
        stmt = (
            select(m)
            .where(
                or_(
                    m.aviso_correo.in_(_DE_VUELTA),
                    and_(m.aviso_correo == EstadoAvisoCorte.CORTE_PENDIENTE.value, m.is_resolved.is_(False)),
                )
            )
            .order_by(m.triggered_at, m.id)
            .limit(limite)
        )
        return [alerta_to_entity(fila) for fila in self.db.scalars(stmt)]

    def cambiar_estado(self, alerta_id: int, desde: EstadoAvisoCorte, hasta: EstadoAvisoCorte) -> bool:
        m = DeviceAlertModel
        cambiadas = self.db.execute(
            update(m).where(m.id == alerta_id, m.aviso_correo == desde.value).values(aviso_correo=hasta.value)
        )
        self.db.commit()
        return cambiadas.rowcount == 1  # type: ignore[attr-defined]
