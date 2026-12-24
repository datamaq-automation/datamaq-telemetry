"""src/infrastructure/sqlalchemy/repositories/avisos_ti_repository.py — Alarmas de TI y correos ya mandados (#327)."""

from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from uuid import uuid4

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from src.domain.auditoria.entities import RegistroAuditoria
from src.domain.telemetria.entities import AlertaDispositivo
from src.domain.telemetria.ports_avisos import RepositorioAvisosTIPort
from src.domain.telemetria.servicios.episodios_ti import TIPOS_DE_TI, CorreoTIEnviado
from src.infrastructure.sqlalchemy.models import AuditLogModel, DeviceAlertModel
from src.infrastructure.sqlalchemy.repositories.auditoria_repository import MySQLAuditoriaRepository
from src.infrastructure.sqlalchemy.repositories.telemetria_mappers import alerta_to_entity

ACCION = "AVISO_TI_ENVIADO"


class MySQLAvisosTIRepository(RepositorioAvisosTIPort):
    """Los envíos quedan en `audit_logs`, no en la alarma: volver a una versión anterior no encuentra valores que no
    conoce, y la ingesta no puede pisarlos al guardar la alarma."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def alarmas(self, desde: datetime) -> list[AlertaDispositivo]:
        m = DeviceAlertModel
        abierta_o_reciente = or_(m.is_resolved.is_(False), m.resolved_at >= desde)
        filas = self.db.scalars(select(m).where(m.alert_type.in_(TIPOS_DE_TI), abierta_o_reciente))
        return [alerta_to_entity(fila) for fila in filas]

    def enviados(self, desde: datetime) -> dict[str, list[CorreoTIEnviado]]:
        m = AuditLogModel
        consulta = select(m).where(m.accion == ACCION, m.registrado_en >= desde)
        por_equipo: defaultdict[str, list[CorreoTIEnviado]] = defaultdict(list)
        for fila in self.db.scalars(consulta):
            tipos = frozenset((fila.metadatos or {}).get("tipos", []))
            por_equipo[fila.recurso_id or ""].append(CorreoTIEnviado(fila.registrado_en, tipos))
        return por_equipo

    def registrar_envio(self, dispositivo_id: str, tipos: Collection[str], momento: datetime) -> None:
        MySQLAuditoriaRepository(self.db).registrar(
            RegistroAuditoria(
                id=str(uuid4()),
                registrado_en=momento,
                categoria="SISTEMA",
                accion=ACCION,
                resultado="EXITO",
                recurso_tipo="dispositivo",
                recurso_id=dispositivo_id,
                metadatos={"tipos": sorted(tipos)},
            )
        )
