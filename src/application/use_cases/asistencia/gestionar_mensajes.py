"""src/application/use_cases/asistencia/gestionar_mensajes.py — Conversación dentro de un caso (#325)."""

import math
from collections.abc import Collection, Sequence
from datetime import datetime, timedelta

from src.application.use_cases.asistencia.gestionar_casos import (
    ActorAsistencia,
    ConsultarCasosUseCase,
    ahora_utc,
    auditar_caso,
)
from src.application.use_cases.gestionar_auditoria import RegistrarEventoAuditoriaUseCase
from src.domain.asistencia.entities import CasoAsistencia, MensajeAsistencia, PedidoMensaje
from src.domain.asistencia.exceptions import (
    CanalApagadoError,
    CasoDuplicadoError,
    ClaveEnvioReutilizadaError,
    LimiteDeMensajesError,
)
from src.domain.asistencia.ports import RepositorioCasosPort
from src.domain.asistencia.ports_mensajes import RepositorioConversacionesPort
from src.domain.asistencia.value_objects import EstadoCaso

MAX_MENSAJES_POR_VENTANA = 20
VENTANA_MENSAJES = timedelta(minutes=10)
# Un usuario recién asignado a la planta no tiene por qué recibir avisos de conversaciones viejas.
VENTANA_SIN_LEER = timedelta(days=30)


def exigir_cupo_de_mensajes(repo: RepositorioConversacionesPort, usuario_id: str, ahora: datetime) -> None:
    envios = repo.envios_desde(usuario_id, ahora - VENTANA_MENSAJES)
    if len(envios) >= MAX_MENSAJES_POR_VENTANA:
        libera = envios[-MAX_MENSAJES_POR_VENTANA] + VENTANA_MENSAJES
        raise LimiteDeMensajesError(max(1, math.ceil((libera - ahora).total_seconds())))


class EnviarMensajeUseCase:
    def __init__(
        self,
        repo_casos: RepositorioCasosPort,
        repo_conversaciones: RepositorioConversacionesPort,
        auditoria: RegistrarEventoAuditoriaUseCase,
        canal_encendido: bool,
    ) -> None:
        self._casos = repo_casos
        self._conversaciones = repo_conversaciones
        self._auditoria = auditoria
        self._canal_encendido = canal_encendido

    def ejecutar(
        self, caso_id: str, texto: str, clave_envio: str, plantas: Collection[str] | None, actor: ActorAsistencia
    ) -> tuple[CasoAsistencia, bool]:
        """Devuelve el caso y si el mensaje es nuevo. Escribir en un caso resuelto lo reabre."""
        consultar = ConsultarCasosUseCase(self._casos)
        caso = consultar.obtener(caso_id, plantas)
        if self._es_repetido(caso_id, texto, clave_envio, actor.usuario_id):
            return caso, False
        if not self._canal_encendido:
            raise CanalApagadoError
        ahora = ahora_utc()
        exigir_cupo_de_mensajes(self._conversaciones, actor.usuario_id, ahora)
        conversacion_id = self._conversaciones.abrir_para_caso(caso_id, caso.pedido.usuario_id, ahora)
        try:
            pedido = PedidoMensaje(conversacion_id, actor.usuario_id, texto, clave_envio)
            mensaje = self._conversaciones.agregar(pedido, ahora)
        except CasoDuplicadoError:
            # Otro envío con la misma clave terminó primero: vale el suyo.
            if not self._es_repetido(caso_id, texto, clave_envio, actor.usuario_id):
                raise
            return consultar.obtener(caso_id, plantas), False
        estado = EstadoCaso.ABIERTO if caso.estado is EstadoCaso.RESUELTO else caso.estado
        self._casos.cambiar_estado(caso_id, estado, ahora)
        auditar_caso(
            self._auditoria,
            "ASISTENCIA_CASO_MENSAJE",
            caso,
            actor,
            mensaje_id=str(mensaje.id),
            antes=caso.estado.value,
            despues=estado.value,
        )
        self._conversaciones.marcar_leido(conversacion_id, actor.usuario_id, mensaje.id)
        return consultar.obtener(caso_id, plantas), True

    def _es_repetido(self, caso_id: str, texto: str, clave_envio: str, usuario_id: str) -> bool:
        existente = self._conversaciones.obtener_por_clave(usuario_id, clave_envio)
        if existente is None:
            return False
        if (existente.conversacion_id, existente.texto) != (self._conversaciones.de_caso(caso_id), texto):
            raise ClaveEnvioReutilizadaError
        return True


class ConsultarMensajesUseCase:
    """`usuario_id=None` es quien contesta desde Chatwoot: no tiene respuestas sin leer."""

    def __init__(self, repo: RepositorioConversacionesPort, canal_encendido: bool) -> None:
        self._repo = repo
        self.canal_encendido = canal_encendido

    def listar(self, caso_id: str) -> list[MensajeAsistencia]:
        conversacion_id = self._repo.de_caso(caso_id)
        return self._repo.listar(conversacion_id) if conversacion_id else []

    def listar_conversacion(self, conversacion_id: str) -> list[MensajeAsistencia]:
        return self._repo.listar(conversacion_id)

    def marcar_conversacion_leida(self, conversacion_id: str, usuario_id: str, hasta_mensaje_id: int) -> None:
        self._repo.marcar_leido(conversacion_id, usuario_id, hasta_mensaje_id)

    def sin_leer(self, casos: Sequence[str], usuario_id: str | None) -> dict[str, int]:
        if usuario_id is None or not casos:
            return {}
        return self._repo.sin_leer(casos, usuario_id, ahora_utc() - VENTANA_SIN_LEER)

    def casos_sin_leer(self, plantas: Collection[str], usuario_id: str | None) -> int:
        if usuario_id is None:
            return 0
        return self._repo.casos_sin_leer(plantas, usuario_id, ahora_utc() - VENTANA_SIN_LEER)

    def marcar_leido(self, caso_id: str, usuario_id: str, hasta_mensaje_id: int) -> None:
        conversacion_id = self._repo.de_caso(caso_id)
        if conversacion_id:
            self._repo.marcar_leido(conversacion_id, usuario_id, hasta_mensaje_id)
