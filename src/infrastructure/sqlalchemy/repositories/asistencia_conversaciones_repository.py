"""src/infrastructure/sqlalchemy/repositories/asistencia_conversaciones_repository.py — Conversaciones de asistencia (#325)."""

from collections.abc import Collection, Sequence
from dataclasses import asdict
from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.asistencia.conversacion import Conversacion
from src.domain.asistencia.entities import MensajeAsistencia, OpcionMensaje, PedidoMensaje
from src.domain.asistencia.exceptions import CasoDuplicadoError
from src.domain.asistencia.guion import EstadoGuion, PasoGuion
from src.domain.asistencia.ports_mensajes import RepositorioConversacionesPort
from src.domain.asistencia.value_objects import AutorMensaje, EntregaMensaje, MotivoAsistencia, QuienAtiende
from src.infrastructure.sqlalchemy.models_asistencia import (
    CasoAsistenciaModel,
    ConversacionAsistenciaModel,
    LecturaAsistenciaModel,
    MensajeAsistenciaModel,
)

C, M, L = ConversacionAsistenciaModel, MensajeAsistenciaModel, LecturaAsistenciaModel


def a_mensaje(fila: MensajeAsistenciaModel) -> MensajeAsistencia:
    return MensajeAsistencia(
        id=fila.id,
        conversacion_id=fila.conversacion_id,
        autor=AutorMensaje(fila.autor),
        texto=fila.texto,
        entrega=EntregaMensaje(fila.entrega),
        creado_en=fila.creado_en,
        usuario_id=fila.usuario_id,
        opciones=tuple(OpcionMensaje(o["titulo"], o["valor"]) for o in fila.opciones_json or ()),
    )


def _guion_desde_json(datos: dict[str, Any]) -> EstadoGuion:
    return EstadoGuion(
        **{
            **datos,
            "paso": PasoGuion(datos["paso"]),
            "motivo": MotivoAsistencia(datos["motivo"]) if datos["motivo"] else None,
            "opciones": tuple(OpcionMensaje(**o) for o in datos["opciones"]),
        }
    )


def a_conversacion(fila: ConversacionAsistenciaModel) -> Conversacion:
    return Conversacion(
        id=fila.id,
        usuario_id=fila.usuario_id,
        atiende=QuienAtiende(fila.atiende),
        actualizada_en=fila.actualizada_en,
        caso_id=fila.caso_id,
        guion=_guion_desde_json(fila.guion_json) if fila.guion_json else None,
        cerrada_en=fila.cerrada_en,
    )


class MySQLConversacionesAsistenciaRepository(RepositorioConversacionesPort):
    """Compatible con MySQL 8 y SQLite. Ver en el puerto quién confirma cada transacción."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def de_caso(self, caso_id: str) -> str | None:
        return self.db.scalar(select(C.id).where(C.caso_id == caso_id))

    def abrir_para_caso(self, caso_id: str, usuario_id: str, momento: datetime) -> str:
        existente = self.de_caso(caso_id)
        if existente:
            return existente
        fila = ConversacionAsistenciaModel(
            id=str(uuid4()),
            caso_id=caso_id,
            usuario_id=usuario_id,
            atiende=QuienAtiende.PERSONA.value,
            creada_en=momento,
            actualizada_en=momento,
            fallos=0,
            proximo_intento_en=momento,
        )
        try:
            with self.db.begin_nested():
                self.db.add(fila)
        except IntegrityError:
            # Otro mensaje del mismo caso la creó recién. La lectura con bloqueo ve lo que ya se confirmó.
            return self.db.scalars(select(C.id).where(C.caso_id == caso_id).with_for_update()).one()
        return fila.id

    def obtener(self, conversacion_id: str, bloquear: bool = False) -> Conversacion | None:
        # Con bloqueo hay que releer: la fila puede haber cambiado desde que este pedido la vio.
        fila = self.db.get(C, conversacion_id, populate_existing=bloquear, with_for_update=bloquear or None)
        return a_conversacion(fila) if fila else None

    def en_curso(self, usuario_id: str) -> Conversacion | None:
        fila = self.db.scalars(select(C).where(C.en_curso_de == usuario_id)).one_or_none()
        return a_conversacion(fila) if fila else None

    def abrir(self, usuario_id: str, guion: EstadoGuion, momento: datetime) -> Conversacion:
        fila = ConversacionAsistenciaModel(
            id=str(uuid4()),
            usuario_id=usuario_id,
            en_curso_de=usuario_id,
            atiende=QuienAtiende.ASISTENTE.value,
            guion_json=asdict(guion),
            creada_en=momento,
            actualizada_en=momento,
            fallos=0,
        )
        try:
            with self.db.begin_nested():
                self.db.add(fila)
        except IntegrityError:
            return a_conversacion(self.db.scalars(select(C).where(C.en_curso_de == usuario_id).with_for_update()).one())
        self.agregar_del_asistente(fila.id, guion.pregunta, guion.opciones, momento)
        return a_conversacion(fila)

    def guardar(self, conversacion: Conversacion) -> None:
        fila = self.db.get_one(C, conversacion.id)
        fila.caso_id, fila.atiende = conversacion.caso_id, conversacion.atiende.value
        fila.guion_json = asdict(conversacion.guion) if conversacion.guion else None
        fila.actualizada_en, fila.cerrada_en = conversacion.actualizada_en, conversacion.cerrada_en
        if conversacion.caso_id is not None or conversacion.cerrada_en is not None:
            fila.en_curso_de = None
        self.db.flush()

    def agregar_del_asistente(
        self,
        conversacion_id: str,
        texto: str,
        opciones: Sequence[OpcionMensaje],
        momento: datetime,
        pedido: tuple[str, str] | None = None,
    ) -> None:
        usuario_id, clave_envio = pedido or (None, None)
        self._insertar(
            MensajeAsistenciaModel(
                conversacion_id=conversacion_id,
                autor=AutorMensaje.ASISTENTE.value,
                usuario_id=usuario_id,
                clave_envio=clave_envio,
                texto=texto,
                opciones_json=[asdict(o) for o in opciones],
                entrega=EntregaMensaje.PENDIENTE.value,
                creado_en=momento,
            )
        )
        self._encolar(conversacion_id, momento)

    def confirmar(self) -> None:
        self.db.commit()

    def _insertar(self, fila: MensajeAsistenciaModel) -> None:
        self.db.add(fila)
        try:
            self.db.flush()
        except IntegrityError as exc:
            self.db.rollback()
            raise CasoDuplicadoError from exc

    def agregar(self, pedido: PedidoMensaje, momento: datetime) -> MensajeAsistencia:
        fila = MensajeAsistenciaModel(
            conversacion_id=pedido.conversacion_id,
            autor=AutorMensaje.CLIENTE.value,
            usuario_id=pedido.usuario_id,
            clave_envio=pedido.clave_envio,
            texto=pedido.texto,
            entrega=EntregaMensaje.PENDIENTE.value,
            creado_en=momento,
        )
        self._insertar(fila)
        self._encolar(pedido.conversacion_id, momento)
        return a_mensaje(fila)

    def _encolar(self, conversacion_id: str, momento: datetime) -> None:
        """Con fallos previos se respeta la espera: un mensaje nuevo no acelera los intentos contra un Chatwoot caído."""
        conversacion = self.db.get_one(ConversacionAsistenciaModel, conversacion_id)
        conversacion.actualizada_en = momento
        if conversacion.fallos == 0:
            conversacion.proximo_intento_en = momento
        self.db.flush()

    def obtener_por_clave(self, usuario_id: str, clave_envio: str) -> MensajeAsistencia | None:
        fila = self.db.scalars(select(M).where(M.usuario_id == usuario_id, M.clave_envio == clave_envio)).one_or_none()
        return a_mensaje(fila) if fila else None

    def listar(self, conversacion_id: str) -> list[MensajeAsistencia]:
        return [
            a_mensaje(f) for f in self.db.scalars(select(M).where(M.conversacion_id == conversacion_id).order_by(M.id))
        ]

    def envios_desde(self, usuario_id: str, desde: datetime) -> list[datetime]:
        propios = (M.usuario_id == usuario_id, M.autor == AutorMensaje.CLIENTE.value, M.creado_en > desde)
        consulta = select(M.creado_en).where(*propios).order_by(M.creado_en)
        return list(self.db.scalars(consulta))

    def marcar_leido(self, conversacion_id: str, usuario_id: str, hasta_mensaje_id: int) -> None:
        ultimo = self.db.scalar(
            select(func.max(M.id)).where(M.conversacion_id == conversacion_id, M.id <= hasta_mensaje_id)
        )
        if ultimo is not None and not self._avanzar(conversacion_id, usuario_id, ultimo):
            try:
                with self.db.begin_nested():
                    self.db.add(
                        LecturaAsistenciaModel(
                            conversacion_id=conversacion_id, usuario_id=usuario_id, hasta_mensaje_id=ultimo
                        )
                    )
            except IntegrityError:
                self._avanzar(conversacion_id, usuario_id, ultimo)  # otra pestaña la creó recién
        self.db.commit()

    def _avanzar(self, conversacion_id: str, usuario_id: str, hasta: int) -> bool:
        """Devuelve si ya había una lectura guardada, aunque no haya avanzado."""
        propia = (L.conversacion_id == conversacion_id, L.usuario_id == usuario_id)
        cambio: CursorResult[Any] = self.db.execute(  # type: ignore[assignment]
            update(L).where(*propia, L.hasta_mensaje_id < hasta).values(hasta_mensaje_id=hasta)
        )
        return cambio.rowcount > 0 or self.db.scalar(select(L.conversacion_id).where(*propia)) is not None

    @staticmethod
    def _condicion_sin_leer(desde: datetime) -> tuple[ColumnElement[bool], ...]:
        return (
            M.autor == AutorMensaje.DATAMAQ.value,
            M.creado_en > desde,
            M.id > func.coalesce(L.hasta_mensaje_id, 0),
        )

    def sin_leer(self, casos: Sequence[str], usuario_id: str, desde: datetime) -> dict[str, int]:
        consulta = (
            select(C.caso_id, func.count())
            .join(M, M.conversacion_id == C.id)
            .outerjoin(L, and_(L.conversacion_id == C.id, L.usuario_id == usuario_id))
            .where(C.caso_id.in_(casos), *self._condicion_sin_leer(desde))
            .group_by(C.caso_id)
        )
        return {caso_id: cantidad for caso_id, cantidad in self.db.execute(consulta) if caso_id}

    def casos_sin_leer(self, plantas: Collection[str], usuario_id: str, desde: datetime) -> int:
        consulta = (
            select(func.count(func.distinct(C.id)))
            .outerjoin(CasoAsistenciaModel, CasoAsistenciaModel.id == C.caso_id)
            .join(M, M.conversacion_id == C.id)
            .outerjoin(L, and_(L.conversacion_id == C.id, L.usuario_id == usuario_id))
            .where(
                or_(CasoAsistenciaModel.planta_id.in_(plantas), C.en_curso_de == usuario_id),
                *self._condicion_sin_leer(desde),
            )
        )
        return self.db.scalar(consulta) or 0
