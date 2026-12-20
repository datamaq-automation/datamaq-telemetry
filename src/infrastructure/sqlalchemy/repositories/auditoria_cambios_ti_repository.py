"""src/infrastructure/sqlalchemy/repositories/auditoria_cambios_ti_repository.py."""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.domain.telemetria.ports import RepositorioAuditoriaCambiosTIPort
from src.infrastructure.sqlalchemy.models import AuditoriaChangesTIModel, DeviceModel, FacilityModel


def _a_registro(cambio: AuditoriaChangesTIModel) -> dict[str, Any]:
    return {
        "id": cambio.id,
        "device_id": cambio.device_id,
        "tipo_cambio": cambio.tipo_cambio,
        "valor_anterior": cambio.valor_anterior,
        "valor_nuevo": cambio.valor_nuevo,
        "motivo": cambio.motivo,
        "commit_git": cambio.commit_git,
        "usuario": cambio.usuario,
        "timestamp": cambio.timestamp,
    }


def _de_la_organizacion(query, organizacion_id: str | None):
    """Restringe a los cambios de medidores de plantas de la organización; ``None`` no restringe."""
    if organizacion_id is None:
        return query
    return (
        query.join(DeviceModel, AuditoriaChangesTIModel.device_id == DeviceModel.id)
        .join(FacilityModel, DeviceModel.facility_id == FacilityModel.id)
        .where(FacilityModel.organization_id == organizacion_id)
    )


class AuditoriaCambiosTIRepository(RepositorioAuditoriaCambiosTIPort):
    """Implementación SQLAlchemy de la auditoría de cambios de TI."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def listar(
        self,
        dispositivo_id: str | None,
        tipo_cambio: str | None,
        desde: datetime | None,
        hasta: datetime | None,
        organizacion_id: str | None = None,
        limite: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        query = _de_la_organizacion(select(AuditoriaChangesTIModel), organizacion_id)
        if dispositivo_id:
            query = query.where(AuditoriaChangesTIModel.device_id == dispositivo_id)
        if tipo_cambio:
            query = query.where(AuditoriaChangesTIModel.tipo_cambio == tipo_cambio)
        if desde:
            query = query.where(AuditoriaChangesTIModel.timestamp >= desde)
        if hasta:
            query = query.where(AuditoriaChangesTIModel.timestamp <= hasta)
        query = query.order_by(AuditoriaChangesTIModel.timestamp.desc()).limit(limite).offset(offset)
        return [_a_registro(c) for c in self._db.scalars(query).all()]

    def obtener(self, cambio_id: int, organizacion_id: str | None = None) -> dict[str, Any] | None:
        consulta = _de_la_organizacion(select(AuditoriaChangesTIModel), organizacion_id)
        cambio = self._db.scalars(consulta.where(AuditoriaChangesTIModel.id == cambio_id)).first()
        if cambio is None:
            return None
        registro = _a_registro(cambio)
        dispositivo = cambio.device
        registro["dispositivo"] = (
            {
                "id": cambio.device_id,
                "alias": dispositivo.name,
                "ubicacion": dispositivo.tag_location,
                "config_actual": {
                    "correccion_angular_fases": dispositivo.ct_phase_angle_offsets,
                    "fases_con_ti": dispositivo.phases_with_ct,
                    "invertido": bool(dispositivo.ct_inverted_phases),
                },
            }
            if dispositivo is not None
            else None
        )
        return registro

    def registrar(self, cambio: dict[str, Any]) -> None:
        val_ant = cambio.get("valor_anterior")
        val_nvo = cambio["valor_nuevo"]
        modelo = AuditoriaChangesTIModel(
            device_id=str(cambio["device_id"]),
            tipo_cambio=str(cambio["tipo_cambio"]),
            valor_anterior=json.dumps(val_ant, ensure_ascii=False) if isinstance(val_ant, dict) else val_ant,
            valor_nuevo=json.dumps(val_nvo, ensure_ascii=False) if isinstance(val_nvo, dict) else str(val_nvo),
            motivo=cambio.get("motivo"),
            commit_git=cambio.get("commit_git"),
            usuario=cambio.get("usuario"),
            timestamp=cambio["timestamp"],
        )
        self._db.add(modelo)
        self._db.commit()
