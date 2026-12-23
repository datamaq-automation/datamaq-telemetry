"""src/infrastructure/sqlalchemy/repositories/asistencia_enlaces_repository.py — Cola y enlace con Chatwoot (#325)."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import case, delete, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.asistencia.canal import Enlace, EstadoRemoto, MensajeRemoto, RepositorioEnlacesPort
from src.domain.asistencia.entities import MensajeAsistencia
from src.domain.asistencia.value_objects import AutorMensaje, EntregaMensaje, EstadoCaso, QuienAtiende
from src.infrastructure.sqlalchemy.models_asistencia import (
    CasoAsistenciaModel,
    ConversacionAsistenciaModel,
    MensajeAsistenciaModel,
)
from src.infrastructure.sqlalchemy.repositories.asistencia_conversaciones_repository import a_conversacion, a_mensaje

C, M, K = ConversacionAsistenciaModel, MensajeAsistenciaModel, CasoAsistenciaModel


class MySQLEnlacesAsistenciaRepository(RepositorioEnlacesPort):
    """Compatible con MySQL 8 y SQLite. Cada operación confirma, según el puerto."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _cambiar(self, orden: Any) -> int:
        resultado: CursorResult[Any] = self.db.execute(orden)  # type: ignore[assignment]
        self.db.commit()
        return resultado.rowcount

    def cerrar_abandonadas(self, sin_mensajes_desde: datetime, momento: datetime) -> int:
        return self._cambiar(
            update(C)
            .where(
                C.en_curso_de.is_not(None),
                C.atiende == QuienAtiende.ASISTENTE.value,
                C.actualizada_en <= sin_mensajes_desde,
            )
            .values(en_curso_de=None, cerrada_en=momento, proximo_intento_en=momento)
        )

    def vencidas(self, momento: datetime, limite: int) -> list[str]:
        consulta = select(C.id).where(C.proximo_intento_en <= momento).order_by(C.proximo_intento_en).limit(limite)
        vencidas = list(self.db.scalars(consulta))
        self.db.commit()
        return vencidas

    def reclamar(self, conversacion_id: str, momento: datetime, hasta: datetime) -> bool:
        propia = (C.id == conversacion_id, C.proximo_intento_en <= momento)
        return self._cambiar(update(C).where(*propia).values(proximo_intento_en=hasta)) > 0

    def programar(self, conversacion_id: str, proximo: datetime, fallos: int) -> None:
        self._cambiar(update(C).where(C.id == conversacion_id).values(proximo_intento_en=proximo, fallos=fallos))

    def liberar(self, conversacion_id: str, reserva: datetime) -> None:
        self._cambiar(
            update(C)
            .where(C.id == conversacion_id)
            .values(
                proximo_intento_en=case((C.proximo_intento_en == reserva, None), else_=C.proximo_intento_en), fallos=0
            )
        )

    def pedir_relectura(self, conversacion_id: str, momento: datetime) -> None:
        self._cambiar(update(C).where(C.id == conversacion_id, C.fallos == 0).values(proximo_intento_en=momento))

    def pedir_relectura_de_no_resueltas(self, momento: datetime) -> None:
        resuelto = select(K.id).where(K.id == C.caso_id, K.estado == EstadoCaso.RESUELTO.value).exists()
        abiertas = (C.chatwoot_conversacion_id.is_not(None), C.cerrada_en.is_(None), ~resuelto, C.fallos == 0)
        self._cambiar(
            update(C).where(*abiertas).values(proximo_intento_en=momento).execution_options(synchronize_session=False)
        )

    def buscar_por_numero(self, numero: int) -> Enlace | None:
        conversacion_id = self.db.scalar(select(C.id).where(C.chatwoot_conversacion_id == numero))
        return self.obtener(conversacion_id) if conversacion_id else None

    def obtener(self, conversacion_id: str) -> Enlace:
        fila = self.db.get_one(C, conversacion_id, populate_existing=True)
        enlace = Enlace(
            conversacion=a_conversacion(fila),
            numero=fila.chatwoot_conversacion_id,
            estado_visto=EstadoRemoto(fila.chatwoot_estado) if fila.chatwoot_estado else None,
            ficha_id=fila.chatwoot_primer_mensaje_id,
            fallos=fila.fallos,
        )
        self.db.commit()
        return enlace

    def anotar(
        self,
        conversacion_id: str,
        *,
        numero: int | None = None,
        estado_visto: EstadoRemoto | None = None,
        ficha_id: int | None = None,
    ) -> None:
        valores: dict[str, object] = {
            "chatwoot_conversacion_id": numero,
            "chatwoot_estado": estado_visto.value if estado_visto else None,
            "chatwoot_primer_mensaje_id": ficha_id,
        }
        con_valor = {k: v for k, v in valores.items() if v is not None}
        self._cambiar(update(C).where(C.id == conversacion_id).values(**con_valor))

    def pendientes(self, conversacion_id: str) -> list[MensajeAsistencia]:
        propios = (M.conversacion_id == conversacion_id, M.entrega == EntregaMensaje.PENDIENTE.value)
        return [a_mensaje(f) for f in self.db.scalars(select(M).where(*propios).order_by(M.id))]

    def marcar_entregado(self, mensaje_id: int, remoto_id: int) -> None:
        entregado = {"entrega": EntregaMensaje.ENTREGADO.value, "chatwoot_mensaje_id": remoto_id}
        self._cambiar(update(M).where(M.id == mensaje_id).values(**entregado))

    def remotos_conocidos(self, conversacion_id: str) -> set[int]:
        consulta = select(M.chatwoot_mensaje_id).where(M.conversacion_id == conversacion_id)
        return {remoto for remoto in self.db.scalars(consulta) if remoto is not None}

    def agregar_de_persona(self, conversacion_id: str, mensajes: Sequence[MensajeRemoto]) -> None:
        for mensaje in mensajes:
            try:
                with self.db.begin_nested():
                    self.db.add(
                        MensajeAsistenciaModel(
                            conversacion_id=conversacion_id,
                            autor=AutorMensaje.DATAMAQ.value,
                            texto=mensaje.texto,
                            entrega=EntregaMensaje.ENTREGADO.value,
                            chatwoot_mensaje_id=mensaje.id,
                            creado_en=mensaje.creado_en,
                        )
                    )
            except IntegrityError:
                continue  # otro proceso lo guardó recién
        self.db.commit()

    def quitar(self, conversacion_id: str, remoto_id: int) -> None:
        propio = (M.conversacion_id == conversacion_id, M.chatwoot_mensaje_id == remoto_id)
        self._cambiar(delete(M).where(*propio, M.autor == AutorMensaje.DATAMAQ.value))
