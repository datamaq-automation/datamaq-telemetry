"""src/infrastructure/sqlalchemy/repositories/sgc_registros_repository.py — Repositorio de registros SGC (#260)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.domain.sgc.plantillas_registros import TipoRegistroSgc
from src.domain.sgc.ports import RepositorioRegistrosSgcPort
from src.domain.sgc.registros import EstadoRegistroSgc, RegistroSgc
from src.infrastructure.sqlalchemy.models_sgc import RegistroSgcModel


def _utc(momento: datetime) -> datetime:
    return momento if momento.tzinfo is not None else momento.replace(tzinfo=timezone.utc)


def _a_entidad(fila: RegistroSgcModel) -> RegistroSgc:
    return RegistroSgc(
        id=fila.id,
        tipo=TipoRegistroSgc(fila.tipo),
        plantilla_version=fila.plantilla_version,
        planta_id=fila.planta_id,
        dispositivo_id=fila.dispositivo_id,
        estado=EstadoRegistroSgc(fila.estado),
        datos=dict(fila.datos_json),
        sha256=fila.sha256,
        creado_por=fila.creado_por,
        creado_en=_utc(fila.creado_en),
        actualizado_en=_utc(fila.actualizado_en),
        cerrado_por=fila.cerrado_por,
        cerrado_en=_utc(fila.cerrado_en) if fila.cerrado_en else None,
        motivo_no_liberado=fila.motivo_no_liberado,
        reemplaza_a_id=fila.reemplaza_a_id,
        motivo_reemplazo=fila.motivo_reemplazo,
    )


class MySQLRegistrosSgcRepository(RepositorioRegistrosSgcPort):
    """Compatible con MySQL 8 y SQLite. No confirma la transacción (ver el contrato del puerto)."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def agregar(self, registro: RegistroSgc) -> None:
        self.db.add(
            RegistroSgcModel(
                id=registro.id,
                tipo=registro.tipo.value,
                plantilla_version=registro.plantilla_version,
                planta_id=registro.planta_id,
                dispositivo_id=registro.dispositivo_id,
                estado=registro.estado.value,
                datos_json=dict(registro.datos),
                creado_por=registro.creado_por,
                creado_en=registro.creado_en,
                actualizado_en=registro.actualizado_en,
                reemplaza_a_id=registro.reemplaza_a_id,
                motivo_reemplazo=registro.motivo_reemplazo,
            )
        )
        self.db.flush()

    def actualizar(self, registro: RegistroSgc) -> None:
        fila = self.db.get_one(RegistroSgcModel, registro.id)
        fila.estado = registro.estado.value
        fila.datos_json = dict(registro.datos)
        fila.sha256 = registro.sha256
        fila.actualizado_en = registro.actualizado_en
        fila.cerrado_por = registro.cerrado_por
        fila.cerrado_en = registro.cerrado_en
        fila.motivo_no_liberado = registro.motivo_no_liberado
        self.db.flush()

    def obtener(self, registro_id: str, *, bloquear: bool = False) -> RegistroSgc | None:
        consulta = select(RegistroSgcModel).where(RegistroSgcModel.id == registro_id)
        if bloquear:
            consulta = consulta.with_for_update().execution_options(populate_existing=True)
        fila = self.db.execute(consulta).scalar_one_or_none()
        return _a_entidad(fila) if fila is not None else None

    def listar(
        self,
        *,
        tipo: TipoRegistroSgc | None = None,
        estado: EstadoRegistroSgc | None = None,
        planta_id: str | None = None,
        dispositivo_id: str | None = None,
        limite: int = 50,
        offset: int = 0,
    ) -> list[RegistroSgc]:
        consulta = select(RegistroSgcModel)
        if tipo is not None:
            consulta = consulta.where(RegistroSgcModel.tipo == tipo.value)
        if estado is not None:
            consulta = consulta.where(RegistroSgcModel.estado == estado.value)
        if planta_id is not None:
            consulta = consulta.where(RegistroSgcModel.planta_id == planta_id)
        if dispositivo_id is not None:
            consulta = consulta.where(RegistroSgcModel.dispositivo_id == dispositivo_id)
        consulta = (
            consulta.order_by(RegistroSgcModel.creado_en.desc(), RegistroSgcModel.id).limit(limite).offset(offset)
        )
        return [_a_entidad(fila) for fila in self.db.execute(consulta).scalars()]

    def reemplazos_de(self, registro_ids: Sequence[str]) -> dict[str, str]:
        if not registro_ids:
            return {}
        consulta = select(RegistroSgcModel.reemplaza_a_id, RegistroSgcModel.id).where(
            RegistroSgcModel.reemplaza_a_id.in_(registro_ids)
        )
        return {original: nuevo for original, nuevo in self.db.execute(consulta) if original is not None}
