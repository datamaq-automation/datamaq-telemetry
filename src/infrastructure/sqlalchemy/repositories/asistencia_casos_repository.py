"""src/infrastructure/sqlalchemy/repositories/asistencia_casos_repository.py — Casos de asistencia técnica (#321)."""

from collections.abc import Collection
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.asistencia.entities import CasoAsistencia, Diagnostico, Hallazgo, PedidoCaso
from src.domain.asistencia.exceptions import CasoDuplicadoError
from src.domain.asistencia.ports import RepositorioCasosPort
from src.domain.asistencia.value_objects import EstadoCaso, MotivoAsistencia, NivelHallazgo, OrigenCaso, ResultadoAviso
from src.domain.telemetria.textos_alerta import para_el_cliente
from src.infrastructure.sqlalchemy.models_asistencia import CasoAsistenciaModel


def _diagnostico_a_json(diagnostico: Diagnostico) -> dict[str, Any]:
    return {
        "hallazgos": [
            {
                "codigo": h.codigo,
                "nivel": h.nivel.value,
                "texto": h.texto,
                "dispositivo_id": h.dispositivo_id,
                "dispositivo_nombre": h.dispositivo_nombre,
                "medido_en": h.medido_en.isoformat() if h.medido_en else None,
            }
            for h in diagnostico.hallazgos
        ],
        "sugerencia": diagnostico.sugerencia,
        "evaluado_en": diagnostico.evaluado_en.isoformat(),
    }


def _diagnostico_desde_json(datos: dict[str, Any]) -> Diagnostico:
    hallazgos = tuple(
        Hallazgo(
            codigo=h["codigo"],
            nivel=NivelHallazgo(h["nivel"]),
            texto=para_el_cliente(h["texto"]),
            dispositivo_id=h["dispositivo_id"],
            dispositivo_nombre=h["dispositivo_nombre"],
            medido_en=datetime.fromisoformat(h["medido_en"]) if h["medido_en"] else None,
        )
        for h in datos["hallazgos"]
    )
    return Diagnostico(hallazgos, datos["sugerencia"], datetime.fromisoformat(datos["evaluado_en"]))


def _a_entidad(fila: CasoAsistenciaModel) -> CasoAsistencia:
    return CasoAsistencia(
        id=fila.id,
        pedido=PedidoCaso(
            planta_id=fila.planta_id,
            motivo=MotivoAsistencia(fila.motivo),
            descripcion=fila.descripcion,
            usuario_id=fila.usuario_id,
            clave_envio=fila.clave_envio,
            dispositivo_id=fila.dispositivo_id,
        ),
        dispositivo_nombre=fila.dispositivo_nombre,
        diagnostico=_diagnostico_desde_json(fila.diagnostico_json),
        estado=EstadoCaso(fila.estado),
        creado_en=fila.creado_en,
        actualizado_en=fila.actualizado_en,
        aviso=ResultadoAviso(fila.aviso),
        origen=OrigenCaso(fila.origen) if fila.origen else OrigenCaso.FORMULARIO,
    )


class MySQLCasosAsistenciaRepository(RepositorioCasosPort):
    """Compatible con MySQL 8 y SQLite. Ver en el puerto quién confirma cada transacción."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def agregar(self, caso: CasoAsistencia) -> None:
        pedido = caso.pedido
        self.db.add(
            CasoAsistenciaModel(
                id=caso.id,
                planta_id=pedido.planta_id,
                dispositivo_id=pedido.dispositivo_id,
                dispositivo_nombre=caso.dispositivo_nombre,
                motivo=pedido.motivo.value,
                estado=caso.estado.value,
                descripcion=pedido.descripcion,
                diagnostico_json=_diagnostico_a_json(caso.diagnostico),
                usuario_id=pedido.usuario_id,
                clave_envio=pedido.clave_envio,
                aviso=caso.aviso.value,
                origen=caso.origen.value,
                creado_en=caso.creado_en,
                actualizado_en=caso.actualizado_en,
            )
        )
        try:
            self.db.flush()
        except IntegrityError as exc:
            self.db.rollback()
            raise CasoDuplicadoError from exc

    def obtener(self, caso_id: str) -> CasoAsistencia | None:
        fila = self.db.get(CasoAsistenciaModel, caso_id)
        return _a_entidad(fila) if fila else None

    def obtener_por_clave(self, usuario_id: str, clave_envio: str) -> CasoAsistencia | None:
        consulta = select(CasoAsistenciaModel).where(
            CasoAsistenciaModel.usuario_id == usuario_id, CasoAsistenciaModel.clave_envio == clave_envio
        )
        fila = self.db.scalars(consulta).one_or_none()
        return _a_entidad(fila) if fila else None

    def listar(self, plantas: Collection[str] | None, estado: EstadoCaso | None, limite: int) -> list[CasoAsistencia]:
        consulta = select(CasoAsistenciaModel)
        if plantas is not None:
            consulta = consulta.where(CasoAsistenciaModel.planta_id.in_(plantas))
        if estado is not None:
            consulta = consulta.where(CasoAsistenciaModel.estado == estado.value)
        orden = (CasoAsistenciaModel.creado_en.desc(), CasoAsistenciaModel.id)
        return [_a_entidad(fila) for fila in self.db.scalars(consulta.order_by(*orden).limit(limite))]

    def altas_desde(self, usuario_id: str, desde: datetime) -> list[datetime]:
        consulta = (
            select(CasoAsistenciaModel.creado_en)
            .where(CasoAsistenciaModel.usuario_id == usuario_id, CasoAsistenciaModel.creado_en > desde)
            .order_by(CasoAsistenciaModel.creado_en)
        )
        return list(self.db.scalars(consulta))

    def cambiar_estado(self, caso_id: str, estado: EstadoCaso, momento: datetime) -> None:
        fila = self.db.get_one(CasoAsistenciaModel, caso_id)
        fila.estado, fila.actualizado_en = estado.value, momento
        fila.resuelto_en = momento if estado is EstadoCaso.RESUELTO else None
        self.db.flush()

    def registrar_aviso(self, caso_id: str, resultado: ResultadoAviso) -> None:
        self.db.get_one(CasoAsistenciaModel, caso_id).aviso = resultado.value
        self.db.commit()
