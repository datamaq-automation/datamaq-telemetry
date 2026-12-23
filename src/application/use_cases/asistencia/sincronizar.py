"""src/application/use_cases/asistencia/sincronizar.py — Lleva y trae los mensajes de los casos (#325).

No consulta por reloj: trabaja con lo que quedó pendiente en la base, por un envío o porque se pidió releer.
Primero se lee y después se escribe. Así un envío que llegó pero no se pudo confirmar se reconoce y no se repite.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

from src.application.use_cases.asistencia.conversar import pedido_del_guion
from src.application.use_cases.asistencia.gestionar_casos import (
    ActorAsistencia,
    CambiarEstadoCasoUseCase,
    CrearCasoUseCase,
    ahora_utc,
)
from src.domain.asistencia.canal import (
    CanalAtencionPort,
    CanalCaidoError,
    ConversacionRemota,
    Enlace,
    EstadoRemoto,
    PedidoRechazadoError,
    RepositorioEnlacesPort,
)
from src.domain.asistencia.conversacion import PLAZO_ABANDONO, Conversacion
from src.domain.asistencia.entities import CasoAsistencia, MensajeAsistencia
from src.domain.asistencia.exceptions import DominioAsistenciaError
from src.domain.asistencia.guion import describir_ficha
from src.domain.asistencia.ports import RepositorioCasosPort
from src.domain.asistencia.ports_mensajes import RepositorioConversacionesPort
from src.domain.asistencia.value_objects import AutorMensaje, EstadoCaso, OrigenCaso, QuienAtiende
from src.domain.telemetria.ports import LoggerPort

PRIMERA_ESPERA = timedelta(minutes=1)
ESPERA_MAXIMA = timedelta(hours=1)
# Más que lo que puede tardar una conversación: si el proceso muere, otro la retoma.
RESERVA = timedelta(minutes=5)
CANAL = ActorAsistencia(usuario_id="chatwoot")


class SincronizarConversacionesUseCase:
    def __init__(
        self,
        enlaces: RepositorioEnlacesPort,
        conversaciones: RepositorioConversacionesPort,
        casos: RepositorioCasosPort,
        canal: CanalAtencionPort,
        crear_caso: CrearCasoUseCase,
        cambiar_estado_caso: CambiarEstadoCasoUseCase,
        nombre_planta: Callable[[str], str],
        logger: LoggerPort,
        avisar_cambio: Callable[[str], None],
    ) -> None:
        """`avisar_cambio`: recibe la conversación cuando cambió algo que el cliente ve."""
        self._enlaces = enlaces
        self._conversaciones = conversaciones
        self._casos = casos
        self._canal = canal
        self._crear_caso = crear_caso
        self._cambiar_estado_caso = cambiar_estado_caso
        self._nombre_planta = nombre_planta
        self._logger = logger
        self._avisar_cambio = avisar_cambio
        self._cambio = False

    def ejecutar(self, limite: int) -> bool:
        """Falso si el canal está caído: quien llama espera más antes de la próxima vuelta."""
        ahora = ahora_utc()
        self._enlaces.cerrar_abandonadas(ahora - PLAZO_ABANDONO, ahora)
        for conversacion_id in self._enlaces.vencidas(ahora, limite):
            momento = ahora_utc()
            reserva = (momento + RESERVA).replace(microsecond=0)  # MySQL guarda segundos, y después se compara
            if not self._enlaces.reclamar(conversacion_id, momento, reserva):
                continue
            self._cambio = False
            try:
                self._sincronizar(conversacion_id)
                self._enlaces.liberar(conversacion_id, reserva)
            except (CanalCaidoError, PedidoRechazadoError) as exc:
                self._reintentar_despues(conversacion_id, str(exc))
                if isinstance(exc, CanalCaidoError):
                    return False
            finally:
                if self._cambio:
                    self._avisar_cambio(conversacion_id)
        return True

    def _reintentar_despues(self, conversacion_id: str, motivo: str) -> None:
        fallos = self._enlaces.obtener(conversacion_id).fallos + 1
        espera = min(PRIMERA_ESPERA * 2 ** min(fallos - 1, 10), ESPERA_MAXIMA)
        self._enlaces.programar(conversacion_id, ahora_utc() + espera, fallos)
        self._logger.warning(
            "asistencia_sincronizacion_fallida", conversacion_id=conversacion_id, fallos=fallos, motivo=motivo
        )

    def _sincronizar(self, conversacion_id: str) -> None:
        enlace = self._enlaces.obtener(conversacion_id)
        if enlace.numero is None:
            numero = self._canal.abrir(conversacion_id, enlace.conversacion.usuario_id)
            self._enlaces.anotar(conversacion_id, numero=numero)
            enlace = replace(enlace, numero=numero)
        numero = enlace.numero or 0
        remota = self._canal.leer(conversacion_id, numero)
        intervino = self._incorporar(enlace, remota)
        if intervino and enlace.conversacion.atiende is QuienAtiende.ASISTENTE:
            self._dejar_a_una_persona(conversacion_id)
        if remota.estado is EstadoRemoto.RESUELTA and enlace.estado_visto is not EstadoRemoto.RESUELTA:
            self._resolver(conversacion_id)

        enlace = self._enlaces.obtener(conversacion_id)
        self._enviar_ficha(enlace, numero)
        enviados = self._enviar_pendientes(enlace.conversacion, numero)
        estado = self._acordar_estado(enlace.conversacion, numero, remota.estado, enviados)
        self._enlaces.anotar(conversacion_id, estado_visto=estado)

    def _incorporar(self, enlace: Enlace, remota: ConversacionRemota) -> bool:
        """Guarda lo que escribió una persona y reconoce lo nuestro que llegó sin confirmar."""
        conversacion_id = enlace.conversacion.id
        conocidos, ficha_id = self._enlaces.remotos_conocidos(conversacion_id), enlace.ficha_id
        pendientes = self._enlaces.pendientes(conversacion_id)
        nuevos = []
        for mensaje in remota.mensajes:
            if mensaje.id in conocidos:
                if mensaje.eliminado and mensaje.autor is AutorMensaje.DATAMAQ:
                    self._enlaces.quitar(conversacion_id, mensaje.id)
                    self._cambio = True
                continue
            if mensaje.id == ficha_id or mensaje.autor is None or mensaje.eliminado:
                continue
            if mensaje.autor is AutorMensaje.DATAMAQ:
                nuevos.append(mensaje)
                continue
            if mensaje.autor is AutorMensaje.CLIENTE and ficha_id is None and self._ficha_publica(enlace.conversacion):
                ficha_id = mensaje.id
                self._enlaces.anotar(conversacion_id, ficha_id=ficha_id)
                continue
            propio = next((p for p in pendientes if p.autor is mensaje.autor), None)
            if propio is not None:
                self._enlaces.marcar_entregado(propio.id, mensaje.id)
                self._cambio = True
                pendientes.remove(propio)
        if nuevos:
            self._enlaces.agregar_de_persona(conversacion_id, nuevos)
            self._cambio = True
        return bool(nuevos)

    def _caso(self, conversacion: Conversacion) -> CasoAsistencia | None:
        return self._casos.obtener(conversacion.caso_id) if conversacion.caso_id else None

    def _ficha_publica(self, conversacion: Conversacion) -> bool:
        """En un caso del formulario, los datos abren la conversación. En el pase del asistente van en una nota."""
        caso = self._caso(conversacion)
        return caso is not None and caso.origen is OrigenCaso.FORMULARIO

    def _dejar_a_una_persona(self, conversacion_id: str) -> None:
        """El asistente calla. Si ya se sabe la planta, nace el caso; si no, la conversación sigue solo con su autor."""
        conversacion = self._conversaciones.obtener(conversacion_id, bloquear=True)
        if conversacion is None or conversacion.atiende is QuienAtiende.PERSONA:
            self._conversaciones.confirmar()
            return
        conversacion = replace(conversacion, atiende=QuienAtiende.PERSONA)
        self._conversaciones.guardar(conversacion)
        self._conversaciones.confirmar()
        guion = conversacion.guion
        if guion is None or guion.planta_id is None or conversacion.cerrada_en is not None:
            return

        def enlazar(caso: CasoAsistencia) -> None:
            self._conversaciones.guardar(replace(conversacion, caso_id=caso.id))

        try:
            actor = ActorAsistencia(conversacion.usuario_id)
            self._crear_caso.ejecutar(pedido_del_guion(conversacion, guion), actor, OrigenCaso.ASISTENTE, enlazar)
        except DominioAsistenciaError as exc:
            self._logger.warning(
                "asistencia_caso_no_creado", conversacion_id=conversacion_id, motivo=type(exc).__name__
            )

    def _resolver(self, conversacion_id: str) -> None:
        """No vale si el cliente escribió y el canal todavía no lo sabe: ese mensaje reabre la conversación."""
        self._conversaciones.confirmar()  # lo leído antes del bloqueo puede estar viejo
        conversacion = self._conversaciones.obtener(conversacion_id, bloquear=True)
        pendientes = self._enlaces.pendientes(conversacion_id)
        if conversacion is None or any(p.autor is AutorMensaje.CLIENTE for p in pendientes):
            self._conversaciones.confirmar()
            return
        if conversacion.caso_id is not None:
            self._cambiar_estado_caso.ejecutar(conversacion.caso_id, EstadoCaso.RESUELTO, CANAL)
        elif conversacion.cerrada_en is None:
            self._conversaciones.guardar(replace(conversacion, cerrada_en=ahora_utc()))
        self._conversaciones.confirmar()
        self._cambio = True

    def _enviar_ficha(self, enlace: Enlace, numero: int) -> None:
        conversacion = enlace.conversacion
        caso = self._caso(conversacion)
        if caso is None or enlace.ficha_id is not None:
            return
        planta = self._nombre_planta(caso.pedido.planta_id)
        texto = describir_ficha(planta, caso)
        if self._canal.tiene_asistente:
            self._canal.anotar_planta(numero, planta)
        if caso.origen is OrigenCaso.FORMULARIO:
            ficha_id = self._canal.escribir_como_cliente(conversacion.id, numero, texto)
        elif self._canal.tiene_asistente:
            ficha_id = self._canal.escribir_como_asistente(numero, texto, privada=True)
        else:
            return
        self._enlaces.anotar(conversacion.id, ficha_id=ficha_id)

    def _enviar_pendientes(self, conversacion: Conversacion, numero: int) -> list[MensajeAsistencia]:
        pendientes, enviados = self._enlaces.pendientes(conversacion.id), []
        self._conversaciones.confirmar()
        for mensaje in pendientes:
            if mensaje.autor is AutorMensaje.CLIENTE:
                remoto_id = self._canal.escribir_como_cliente(conversacion.id, numero, mensaje.texto)
            elif self._canal.tiene_asistente:
                remoto_id = self._canal.escribir_como_asistente(numero, mensaje.texto)
            else:
                continue
            self._enlaces.marcar_entregado(mensaje.id, remoto_id)
            self._cambio = True
            enviados.append(mensaje)
        return enviados

    def _acordar_estado(
        self, conversacion: Conversacion, numero: int, actual: EstadoRemoto, enviados: list[MensajeAsistencia]
    ) -> EstadoRemoto:
        """Se compara en cada vuelta: si un cambio falla, se repite en la siguiente.

        Una conversación que atiende una persona no puede quedar `pending`: DataMaq no la vería entre las abiertas.
        """
        escribio_el_cliente = any(m.autor is AutorMensaje.CLIENTE for m in enviados)
        if escribio_el_cliente and actual in (EstadoRemoto.RESUELTA, EstadoRemoto.POSPUESTA):
            # El canal la reabre solo, como si la atendiera el asistente.
            con_asistente = self._canal.tiene_asistente and actual is EstadoRemoto.RESUELTA
            actual = EstadoRemoto.ATIENDE_ASISTENTE if con_asistente else EstadoRemoto.ABIERTA
        deseado = actual
        if conversacion.cerrada_en is not None:
            deseado = EstadoRemoto.RESUELTA
        elif conversacion.atiende is QuienAtiende.PERSONA and actual is EstadoRemoto.ATIENDE_ASISTENTE:
            deseado = EstadoRemoto.ABIERTA
        if deseado is not actual and self._canal.tiene_asistente:
            self._canal.cambiar_estado(numero, deseado)
        return deseado
