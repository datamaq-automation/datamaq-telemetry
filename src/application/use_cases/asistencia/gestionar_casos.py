"""src/application/use_cases/asistencia/gestionar_casos.py — Alta, consulta y seguimiento de casos (#321)."""

import math
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

import structlog

from src.application.dtos.audit_dto import RegistrarAuditLogDTO
from src.application.use_cases.asistencia.diagnosticar import DiagnosticarUseCase
from src.application.use_cases.gestionar_auditoria import RegistrarEventoAuditoriaUseCase
from src.domain.asistencia.entities import CasoAsistencia, PedidoCaso
from src.domain.asistencia.exceptions import (
    CasoDuplicadoError,
    CasoNoEncontradoError,
    ClaveEnvioReutilizadaError,
    LimiteDeCasosError,
)
from src.domain.asistencia.ports import AvisoCasoPort, RepositorioCasosPort
from src.domain.asistencia.ports_mensajes import RepositorioConversacionesPort
from src.domain.asistencia.value_objects import EstadoCaso, MotivoAsistencia, OrigenCaso, ResultadoAviso
from src.domain.telemetria.ports import RepositorioDispositivosPort

logger = structlog.get_logger("asistencia")

MAX_CASOS_POR_VENTANA = 5
VENTANA_ALTAS = timedelta(hours=1)


@dataclass(frozen=True)
class ActorAsistencia:
    usuario_id: str
    email: str | None = None
    ip: str | None = None


def ahora_utc() -> datetime:
    # Sin fracción: MySQL redondea al segundo y la hora guardada podría quedar en el futuro.
    return datetime.now(timezone.utc).replace(microsecond=0)


def auditar_caso(
    auditoria: RegistrarEventoAuditoriaUseCase, accion: str, caso: CasoAsistencia, actor: ActorAsistencia, **mas: str
) -> None:
    """Confirma la transacción. Nunca incluye la descripción: puede tener datos personales."""
    auditoria.ejecutar(
        RegistrarAuditLogDTO(
            categoria="SISTEMA",
            accion=accion,
            resultado="EXITO",
            actor_usuario_id=actor.usuario_id,
            actor_email=actor.email,
            actor_ip=actor.ip,
            recurso_tipo="asistencia_caso",
            recurso_id=caso.id,
            metadatos={"planta_id": caso.pedido.planta_id, "motivo": caso.pedido.motivo.value, **mas},
        )
    )


class CrearCasoUseCase:
    """Quien llama ya comprobó que el usuario puede ver la planta."""

    def __init__(
        self,
        repo: RepositorioCasosPort,
        diagnosticar: DiagnosticarUseCase,
        repo_dispositivos: RepositorioDispositivosPort,
        auditoria: RegistrarEventoAuditoriaUseCase,
        conversaciones: RepositorioConversacionesPort | None = None,
    ) -> None:
        """`conversaciones`: con el canal encendido, todo caso llega a donde contesta DataMaq."""
        self._repo = repo
        self._conversaciones = conversaciones
        self._diagnosticar = diagnosticar
        self._repo_dispositivos = repo_dispositivos
        self._auditoria = auditoria

    def ejecutar(
        self,
        pedido: PedidoCaso,
        actor: ActorAsistencia,
        origen: OrigenCaso = OrigenCaso.FORMULARIO,
        al_crear: Callable[[CasoAsistencia], None] | None = None,
    ) -> tuple[CasoAsistencia, bool]:
        """Devuelve el caso y si es nuevo. El diagnóstico lo calcula el servidor, nunca lo manda el cliente.

        `al_crear` corre antes de confirmar, en la misma transacción.
        """
        existente = self._repetido(pedido)
        if existente is not None:
            return existente, False
        ahora = ahora_utc()
        self._exigir_cupo(pedido.usuario_id, ahora)
        diagnostico = self._diagnosticar.ejecutar(pedido.planta_id, pedido.motivo, pedido.dispositivo_id)
        equipo = self._repo_dispositivos.obtener_por_id(pedido.dispositivo_id) if pedido.dispositivo_id else None
        caso = CasoAsistencia(
            id=str(uuid.uuid4()),
            pedido=pedido,
            dispositivo_nombre=equipo.nombre if equipo else None,
            diagnostico=diagnostico,
            estado=EstadoCaso.ABIERTO,
            creado_en=ahora,
            actualizado_en=ahora,
            origen=origen,
        )
        try:
            self._repo.agregar(caso)
        except CasoDuplicadoError:
            # Otro envío con la misma clave terminó primero: vale el suyo.
            existente = self._repetido(pedido)
            if existente is None:
                raise
            return existente, False
        if al_crear is not None:
            al_crear(caso)
        elif self._conversaciones is not None:
            self._conversaciones.abrir_para_caso(caso.id, pedido.usuario_id, ahora)
        auditar_caso(self._auditoria, "ASISTENCIA_CASO_CREADO", caso, actor)
        return caso, True

    def _repetido(self, pedido: PedidoCaso) -> CasoAsistencia | None:
        existente = self._repo.obtener_por_clave(pedido.usuario_id, pedido.clave_envio)
        if existente is not None and existente.pedido != pedido:
            raise ClaveEnvioReutilizadaError
        return existente

    def _exigir_cupo(self, usuario_id: str, ahora: datetime) -> None:
        altas = self._repo.altas_desde(usuario_id, ahora - VENTANA_ALTAS)
        if len(altas) < MAX_CASOS_POR_VENTANA:
            return
        # Se libera un lugar cuando sale de la ventana el alta que hoy completa el cupo.
        libera = altas[-MAX_CASOS_POR_VENTANA] + VENTANA_ALTAS
        raise LimiteDeCasosError(max(1, math.ceil((libera - ahora).total_seconds())))


class ConsultarCasosUseCase:
    def __init__(self, repo: RepositorioCasosPort) -> None:
        self._repo = repo

    def listar(self, plantas: Collection[str] | None, estado: EstadoCaso | None, limite: int) -> list[CasoAsistencia]:
        return self._repo.listar(plantas, estado, limite)

    def obtener(self, caso_id: str, plantas: Collection[str] | None) -> CasoAsistencia:
        """`plantas=None` es acceso global. Un caso ajeno da el mismo error que uno inexistente."""
        caso = self._repo.obtener(caso_id)
        if caso is None or (plantas is not None and caso.pedido.planta_id not in plantas):
            raise CasoNoEncontradoError(caso_id)
        return caso


class CambiarEstadoCasoUseCase:
    def __init__(self, repo: RepositorioCasosPort, auditoria: RegistrarEventoAuditoriaUseCase) -> None:
        self._repo = repo
        self._auditoria = auditoria

    def ejecutar(self, caso_id: str, estado: EstadoCaso, actor: ActorAsistencia) -> CasoAsistencia:
        caso = self._repo.obtener(caso_id)
        if caso is None:
            raise CasoNoEncontradoError(caso_id)
        if caso.estado is estado:
            return caso
        ahora = ahora_utc()
        self._repo.cambiar_estado(caso_id, estado, ahora)
        auditar_caso(
            self._auditoria, "ASISTENCIA_CASO_ESTADO", caso, actor, antes=caso.estado.value, despues=estado.value
        )
        return replace(caso, estado=estado, actualizado_en=ahora)


class AvisarCasoUseCase:
    """Corre después de responder. Si el correo falla, el caso queda guardado con el resultado del aviso."""

    def __init__(self, repo: RepositorioCasosPort, aviso: AvisoCasoPort) -> None:
        self._repo = repo
        self._aviso = aviso

    def ejecutar(self, caso_id: str, planta_nombre: str, motivo: MotivoAsistencia) -> None:
        resultado = self._aviso.avisar(caso_id, planta_nombre, motivo)
        self._repo.registrar_aviso(caso_id, resultado)
        registrar = logger.info if resultado is ResultadoAviso.ENVIADO else logger.warning
        registrar("asistencia_caso_aviso", caso_id=caso_id, resultado=resultado.value)
