"""src/application/use_cases/asistencia/conversar.py — Panel de asistencia: el asistente automático contesta (#325)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from src.application.use_cases.asistencia.diagnosticar import DiagnosticarUseCase
from src.application.use_cases.asistencia.gestionar_casos import ActorAsistencia, CrearCasoUseCase, ahora_utc
from src.application.use_cases.asistencia.gestionar_mensajes import EnviarMensajeUseCase, exigir_cupo_de_mensajes
from src.domain.asistencia import textos_guion as textos
from src.domain.asistencia.conversacion import Conversacion
from src.domain.asistencia.entities import CasoAsistencia, Diagnostico, PedidoCaso, PedidoMensaje
from src.domain.asistencia.exceptions import (
    CanalApagadoError,
    CasoDuplicadoError,
    ClaveEnvioReutilizadaError,
    ConversacionCerradaError,
    ConversacionNoEncontradaError,
    LimiteDeCasosError,
)
from src.domain.asistencia.guion import (
    PERSONA,
    Desenlace,
    Elegible,
    EstadoGuion,
    FuentesGuion,
    GuionAsistencia,
    Turno,
)
from src.domain.asistencia.ports_mensajes import RepositorioConversacionesPort
from src.domain.asistencia.value_objects import AutorMensaje, MotivoAsistencia, OrigenCaso, QuienAtiende
from src.domain.telemetria.ports import RepositorioDispositivosPort


@dataclass(frozen=True)
class Entrada:
    """Lo que mandó el cliente: texto libre o el valor de una opción, nunca los dos."""

    clave_envio: str
    texto: str | None = None
    valor: str | None = None


@dataclass(frozen=True)
class ContextoPantalla:
    """Dónde estaba el cliente al escribir. Es una pista: lo que no puede ver se ignora."""

    planta_id: str | None = None
    dispositivo_id: str | None = None


@dataclass(frozen=True)
class ResultadoTurno:
    conversacion: Conversacion
    es_nuevo: bool
    caso_creado: CasoAsistencia | None = None


def pedido_del_guion(conversacion: Conversacion, estado: EstadoGuion) -> PedidoCaso:
    return PedidoCaso(
        planta_id=estado.planta_id or "",
        motivo=estado.motivo or MotivoAsistencia.OTRO,
        descripcion=estado.detalle or textos.DESCRIPCION_SIN_DETALLE,
        usuario_id=conversacion.usuario_id,
        clave_envio=conversacion.id,  # un solo caso por conversación
        dispositivo_id=estado.dispositivo_id,
    )


class _Fuentes(FuentesGuion):
    def __init__(
        self, plantas: Mapping[str, str], dispositivos: RepositorioDispositivosPort, diagnosticar: DiagnosticarUseCase
    ) -> None:
        self._plantas = plantas
        self._dispositivos = dispositivos
        self._diagnosticar = diagnosticar

    def plantas(self) -> Sequence[Elegible]:
        return sorted((Elegible(i, n) for i, n in self._plantas.items()), key=lambda e: e.nombre.casefold())

    def equipos(self, planta_id: str) -> Sequence[Elegible]:
        equipos = self._dispositivos.listar(planta_id=planta_id) if planta_id in self._plantas else []
        return [Elegible(e.id, e.nombre) for e in sorted(equipos, key=lambda e: (not e.esta_activo, e.nombre))]

    def diagnosticar(self, planta_id: str, motivo: MotivoAsistencia, dispositivo_id: str | None) -> Diagnostico:
        return self._diagnosticar.ejecutar(planta_id, motivo, dispositivo_id)


class ConversarUseCase:
    """`plantas` son las que ve el usuario: id y nombre. El superadmin no llega acá."""

    def __init__(
        self,
        repo: RepositorioConversacionesPort,
        dispositivos: RepositorioDispositivosPort,
        diagnosticar: DiagnosticarUseCase,
        crear_caso: CrearCasoUseCase,
        enviar_en_caso: EnviarMensajeUseCase,
        encendido: bool,
    ) -> None:
        self._repo = repo
        self._dispositivos = dispositivos
        self._diagnosticar = diagnosticar
        self._crear_caso = crear_caso
        self._enviar_en_caso = enviar_en_caso
        self.encendido = encendido

    def sin_terminar(self, usuario_id: str) -> Conversacion | None:
        conversacion = self._repo.en_curso(usuario_id)
        vigente = conversacion is not None and not conversacion.esta_abandonada(ahora_utc())
        return conversacion if vigente else None

    def obtener(self, conversacion_id: str, usuario_id: str) -> Conversacion:
        """Solo su autor. Quien llama comprueba además la planta si ya hay caso."""
        conversacion = self._repo.obtener(conversacion_id)
        if conversacion is None or conversacion.usuario_id != usuario_id:
            raise ConversacionNoEncontradaError
        return conversacion

    def empezar(
        self, entrada: Entrada, contexto: ContextoPantalla, plantas: Mapping[str, str], actor: ActorAsistencia
    ) -> ResultadoTurno:
        """Si el usuario ya tiene una sin terminar, sigue en esa."""
        repetido = self._repetido(entrada, actor.usuario_id, None)
        if repetido is not None:
            return repetido
        self._exigir_encendido()
        ahora = ahora_utc()
        exigir_cupo_de_mensajes(self._repo, actor.usuario_id, ahora)
        conversacion = self._repo.en_curso(actor.usuario_id)
        if conversacion is not None and conversacion.esta_abandonada(ahora):
            self._repo.guardar(replace(conversacion, cerrada_en=ahora))
            conversacion = None
        if conversacion is None:
            conversacion = self._repo.abrir(actor.usuario_id, self._estado_inicial(contexto, plantas), ahora)
        return self._turno(conversacion.id, entrada, plantas, actor)

    def continuar(
        self, conversacion_id: str, entrada: Entrada, plantas: Mapping[str, str], actor: ActorAsistencia
    ) -> ResultadoTurno:
        self.obtener(conversacion_id, actor.usuario_id)
        repetido = self._repetido(entrada, actor.usuario_id, conversacion_id)
        if repetido is not None:
            return repetido
        self._exigir_encendido()
        exigir_cupo_de_mensajes(self._repo, actor.usuario_id, ahora_utc())
        return self._turno(conversacion_id, entrada, plantas, actor)

    def _exigir_encendido(self) -> None:
        if not self.encendido:
            raise CanalApagadoError

    def _estado_inicial(self, contexto: ContextoPantalla, plantas: Mapping[str, str]) -> EstadoGuion:
        equipo = self._dispositivos.obtener_por_id(contexto.dispositivo_id) if contexto.dispositivo_id else None
        if equipo is not None and equipo.planta_id in plantas and contexto.planta_id in (None, equipo.planta_id):
            return EstadoGuion(planta_id=equipo.planta_id, sugerido_id=equipo.id)
        return EstadoGuion(planta_id=contexto.planta_id if contexto.planta_id in plantas else None)

    def _repetido(self, entrada: Entrada, usuario_id: str, conversacion_id: str | None) -> ResultadoTurno | None:
        existente = self._repo.obtener_por_clave(usuario_id, entrada.clave_envio)
        if existente is None:
            return None
        dicho = entrada.texto
        if existente.autor is AutorMensaje.ASISTENTE:
            dicho = existente.texto  # era una opción vencida: no quedó mensaje del cliente con qué comparar
        elif entrada.valor is not None:
            mensajes = self._repo.listar(existente.conversacion_id)
            titulos = {o.titulo for m in mensajes for o in m.opciones if o.valor == entrada.valor}
            dicho = existente.texto if existente.texto in titulos else None
        if existente.texto != dicho or conversacion_id not in (None, existente.conversacion_id):
            raise ClaveEnvioReutilizadaError
        return ResultadoTurno(self.obtener(existente.conversacion_id, usuario_id), es_nuevo=False)

    def _turno(
        self, conversacion_id: str, entrada: Entrada, plantas: Mapping[str, str], actor: ActorAsistencia
    ) -> ResultadoTurno:
        try:
            return self._contestar(conversacion_id, entrada, plantas, actor)
        except CasoDuplicadoError:
            # Otro envío con la misma clave terminó primero: vale el suyo.
            repetido = self._repetido(entrada, actor.usuario_id, conversacion_id)
            if repetido is None:
                raise
            return repetido

    def _contestar(
        self, conversacion_id: str, entrada: Entrada, plantas: Mapping[str, str], actor: ActorAsistencia
    ) -> ResultadoTurno:
        conversacion = self._repo.obtener(conversacion_id, bloquear=True)
        if conversacion is None:
            raise ConversacionNoEncontradaError
        if conversacion.atiende is QuienAtiende.PERSONA:
            return self._decirle_a_una_persona(conversacion, entrada, plantas, actor)
        if conversacion.cerrada_en is not None or conversacion.guion is None:
            raise ConversacionCerradaError
        guion = GuionAsistencia(_Fuentes(plantas, self._dispositivos, self._diagnosticar))
        if entrada.valor is not None:
            turno = guion.elegir(conversacion.guion, entrada.valor)
        else:
            turno = guion.escribir(conversacion.guion, entrada.texto or "")
        ahora = ahora_utc()
        if turno.dicho is not None:
            pedido = PedidoMensaje(conversacion_id, actor.usuario_id, turno.dicho, entrada.clave_envio)
            self._repo.agregar(pedido, ahora)
        conversacion = replace(conversacion, guion=turno.estado, actualizada_en=ahora)
        if turno.desenlace is Desenlace.PASA_A_PERSONA:
            return self._pasar_a_persona(conversacion, turno, actor)
        clave = None if turno.dicho is not None else (actor.usuario_id, entrada.clave_envio)
        self._repo.agregar_del_asistente(conversacion_id, turno.respuesta, turno.opciones, ahora, clave)
        if turno.desenlace is Desenlace.TERMINA:
            conversacion = replace(conversacion, cerrada_en=ahora)
        self._repo.guardar(conversacion)
        self._repo.confirmar()
        return ResultadoTurno(conversacion, es_nuevo=True)

    def _pasar_a_persona(self, conversacion: Conversacion, turno: Turno, actor: ActorAsistencia) -> ResultadoTurno:
        """Recién acá nace el caso. Todo se confirma junto, con la auditoría del alta."""
        estado, ahora = turno.estado, conversacion.actualizada_en
        pedido = pedido_del_guion(conversacion, estado)

        def enlazar(caso: CasoAsistencia) -> None:
            self._repo.agregar_del_asistente(conversacion.id, turno.respuesta, (), ahora)
            self._repo.guardar(replace(conversacion, caso_id=caso.id, atiende=QuienAtiende.PERSONA))

        try:
            caso, _ = self._crear_caso.ejecutar(pedido, actor, OrigenCaso.ASISTENTE, enlazar)
        except LimiteDeCasosError:
            estado = replace(estado, pide_persona=False, pregunta=textos.LIMITE_DE_PEDIDOS, opciones=(PERSONA,))
            self._repo.agregar_del_asistente(conversacion.id, textos.LIMITE_DE_PEDIDOS, (PERSONA,), ahora)
            conversacion = replace(conversacion, guion=estado)
            self._repo.guardar(conversacion)
            self._repo.confirmar()
            return ResultadoTurno(conversacion, es_nuevo=True)
        return ResultadoTurno(replace(conversacion, caso_id=caso.id, atiende=QuienAtiende.PERSONA), True, caso)

    def _decirle_a_una_persona(
        self, conversacion: Conversacion, entrada: Entrada, plantas: Mapping[str, str], actor: ActorAsistencia
    ) -> ResultadoTurno:
        """Una opción elegida tarde no se guarda: la conversación queda igual."""
        if entrada.texto is None:
            self._repo.confirmar()  # libera el bloqueo
            return ResultadoTurno(conversacion, es_nuevo=False)
        if conversacion.caso_id is not None:
            self._enviar_en_caso.ejecutar(conversacion.caso_id, entrada.texto, entrada.clave_envio, set(plantas), actor)
            return ResultadoTurno(conversacion, es_nuevo=True)
        if conversacion.cerrada_en is not None:
            raise ConversacionCerradaError
        pedido = PedidoMensaje(conversacion.id, actor.usuario_id, entrada.texto, entrada.clave_envio)
        self._repo.agregar(pedido, ahora_utc())
        self._repo.confirmar()
        return ResultadoTurno(conversacion, es_nuevo=True)
