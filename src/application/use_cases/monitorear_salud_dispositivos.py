# src/application/use_cases/monitorear_salud_dispositivos.py
from datetime import datetime, timezone
from typing import ClassVar
from zoneinfo import ZoneInfo

from src.application.dtos.alerta_dto import AlertaResponseDTO
from src.application.mappers.alerta_mapper import AlertaMapper
from src.domain.automate.entities import TransicionConectividadAutomate
from src.domain.automate.ports import RepositorioTransicionesConectividadPort
from src.domain.automate.value_objects import OrigenTransicionConectividad
from src.domain.telemetria.entities import AlertaDispositivo, Dispositivo
from src.domain.telemetria.ports import (
    LoggerPort,
    NotificadorAlertasPort,
    PublicadorEventosPort,
    RepositorioDispositivosPort,
    RepositorioTelemetriaPort,
)
from src.domain.telemetria.ports_avisos import RepositorioAvisosCortePort
from src.domain.telemetria.services import CooldownNotificacionesAlertasService
from src.domain.telemetria.value_objects import (
    EstadoAvisoCorte,
    EstadoDispositivo,
    ReglaAlertaConectividad,
    ResultadoEnvioCorreo,
    SeveridadAlerta,
)

ZONA_BUENOS_AIRES = ZoneInfo("America/Argentina/Buenos_Aires")


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


def formatear_fecha_hora_ba(dt: datetime) -> tuple[str, str]:
    """Devuelve (HH:MM, DD/MM) en America/Argentina/Buenos_Aires."""
    dt_utc = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    dt_ba = dt_utc.astimezone(ZONA_BUENOS_AIRES)
    return dt_ba.strftime("%H:%M"), dt_ba.strftime("%d/%m")


def _construir_alerta_conectividad(
    dev: Dispositivo, momento_actual: datetime, segundos_inactivo: float, timeout_segundos: int
) -> AlertaDispositivo:
    """Instancia la entidad AlertaDispositivo de PÉRDIDA_COMUNICACIÓN."""
    if dev.visto_por_ultima_vez is not None:
        hh_mm, dd_mm = formatear_fecha_hora_ba(dev.visto_por_ultima_vez)
        mensaje = f"Medidor sin comunicación desde las {hh_mm} del {dd_mm}"
    else:
        mensaje = "Medidor sin comunicación"
    return AlertaDispositivo(
        id=None,
        dispositivo_id=dev.id,
        tipo_alerta="PÉRDIDA_COMUNICACIÓN",
        severidad=SeveridadAlerta.CRITICAL,
        mensaje=mensaje,
        esta_resuelta=False,
        disparada_en=momento_actual,
        valor_medido=segundos_inactivo,
        valor_umbral=float(timeout_segundos),
        unidad="s",
        categoria="CONECTIVIDAD",
    )


class MonitorearSaludDispositivosUseCase:
    """Caso de uso de watchdog de backend que verifica periódicamente si los dispositivos

    han superado el tiempo límite de transmisión sin recibir telemetría (SLA de conectividad).
    """

    _cooldown_notificaciones: ClassVar[CooldownNotificacionesAlertasService] = CooldownNotificacionesAlertasService()
    _notificador: ClassVar[NotificadorAlertasPort | None] = None
    _destinatarios: ClassVar[list[str]] = []

    def __init__(
        self,
        repo_dispositivos: RepositorioDispositivosPort,
        repo_telemetria: RepositorioTelemetriaPort,
        publicador: PublicadorEventosPort | None = None,
        logger: LoggerPort | None = None,
        regla: ReglaAlertaConectividad | None = None,
        generar_alerta: bool = True,
        repo_transiciones_automate: RepositorioTransicionesConectividadPort | None = None,
        repo_avisos: RepositorioAvisosCortePort | None = None,
    ) -> None:
        """`generar_alerta=False` solo marca OFFLINE, sin abrir la alerta PÉRDIDA_COMUNICACIÓN (#19: su texto y su
        activación los decide el dueño; en producción la controla DISPOSITIVO_OFFLINE_ALERTA_HABILITADA)."""
        self._repo_dispositivos = repo_dispositivos
        self._repo_telemetria = repo_telemetria
        self._publicador = publicador
        self._logger = logger
        self._regla = regla or ReglaAlertaConectividad()
        self._generar_alerta = generar_alerta
        self._repo_transiciones_automate = repo_transiciones_automate
        self._repo_avisos = repo_avisos

    @classmethod
    def configurar_notificador(
        cls,
        notificador: NotificadorAlertasPort | None,
        destinatarios: list[str] | None = None,
    ) -> None:
        cls._notificador = notificador
        cls._destinatarios = destinatarios or []

    @classmethod
    def _hay_a_quien_avisar(cls) -> bool:
        return cls._notificador is not None and bool(cls._destinatarios)

    @classmethod
    def marcar_recuperacion(cls, alerta: AlertaDispositivo, momento_vuelta: datetime) -> None:
        """Resuelve la alerta de corte con la hora de vuelta y deja pendiente el correo.

        No lo manda: la llama también la ingesta, que no puede esperar al servidor de correo. Lo manda el monitor
        en su próxima vuelta (#322). Quien llama guarda la alerta.
        """
        hh_mm, dd_mm = formatear_fecha_hora_ba(momento_vuelta)
        alerta.marcar_resuelta(
            momento_vuelta,
            observaciones=f"Medidor volvió a transmitir a las {hh_mm} del {dd_mm}",
        )
        cls._cooldown_notificaciones.resetear(alerta.dispositivo_id, alerta.tipo_alerta)
        if cls._hay_a_quien_avisar():
            alerta.anotar_aviso_de_vuelta()

    def _despachar_alerta_conectividad(
        self, alerta: AlertaDispositivo, dev: Dispositivo, segundos_inactivo: float
    ) -> None:
        if self._hay_a_quien_avisar():
            # Reabierta tras cerrarla a mano: el corte ya se avisó hace poco y no se repite.
            avisado = not self._cooldown_notificaciones.debe_notificar(alerta.dispositivo_id, alerta.tipo_alerta)
            alerta.aviso_correo = EstadoAvisoCorte.CORTE_ENVIADO if avisado else EstadoAvisoCorte.CORTE_PENDIENTE
        self._repo_telemetria.guardar_alerta(alerta)
        if self._publicador:
            self._publicador.publicar_telemetria_en_vivo(
                f"telemetria/alertas/{dev.device_uid.valor}",
                AlertaMapper.to_dto(alerta).model_dump(mode="json"),
            )
        if self._logger:
            self._logger.warning(
                "alerta_corte_comunicacion_generada",
                dispositivo_id=dev.id,
                mac=dev.device_uid.valor,
                segundos_inactivo=segundos_inactivo,
            )

    def _apagar_desactivado(self, dev: Dispositivo) -> None:
        """Corrige un desactivado que figura ONLINE (desactivado por fuera de la API, o antes de #552).

        Sin alerta ni transición de corte: no es una pérdida de comunicación.
        """
        if dev.estado != EstadoDispositivo.ONLINE:
            return
        dev.marcar_offline()
        self._repo_dispositivos.actualizar_heartbeat(dev.id, dev.estado, dev.visto_por_ultima_vez)
        if self._logger:
            self._logger.info(
                "dispositivo_desactivado_marcado_offline", dispositivo_id=dev.id, mac=dev.device_uid.valor
            )

    def _evaluar_dispositivo(self, dev: Dispositivo, momento_actual: datetime) -> AlertaDispositivo | None:
        if not dev.esta_activo:
            self._apagar_desactivado(dev)
            return None
        if dev.visto_por_ultima_vez is None:
            return None

        segundos_inactivo = (momento_actual - dev.visto_por_ultima_vez).total_seconds()
        if segundos_inactivo <= self._regla.timeout_segundos:
            self._resolver_si_recuperado(dev)
            return None

        if dev.estado == EstadoDispositivo.ONLINE:
            dev.marcar_offline()
            self._repo_dispositivos.actualizar_heartbeat(dev.id, dev.estado, dev.visto_por_ultima_vez)
            if self._repo_transiciones_automate is not None and (dev.modelo or "").startswith("Automate"):
                self._repo_transiciones_automate.guardar(
                    TransicionConectividadAutomate(
                        dispositivo_id=dev.id,
                        estado=EstadoDispositivo.OFFLINE,
                        t_utc=dev.visto_por_ultima_vez,
                        origen=OrigenTransicionConectividad.TIMEOUT,
                    )
                )
            if self._logger:
                self._logger.info(
                    "dispositivo_marcado_offline",
                    dispositivo_id=dev.id,
                    mac=dev.device_uid.valor,
                    segundos_inactivo=round(segundos_inactivo),
                )

        if not self._generar_alerta:
            return None

        alertas_abiertas = self._repo_telemetria.listar_alertas(
            dispositivo_id=dev.id, solo_abiertas=True, severidad=SeveridadAlerta.CRITICAL.value
        )
        if any(a.tipo_alerta == "PÉRDIDA_COMUNICACIÓN" or a.categoria == "CONECTIVIDAD" for a in alertas_abiertas):
            return None

        alerta = _construir_alerta_conectividad(dev, momento_actual, segundos_inactivo, self._regla.timeout_segundos)
        self._despachar_alerta_conectividad(alerta, dev, segundos_inactivo)
        return alerta

    def _resolver_si_recuperado(self, dev: Dispositivo) -> None:
        if dev.visto_por_ultima_vez is None:
            return
        if dev.estado == EstadoDispositivo.OFFLINE:
            dev.marcar_online(dev.visto_por_ultima_vez)
            self._repo_dispositivos.actualizar_heartbeat(dev.id, dev.estado, dev.visto_por_ultima_vez)
        alertas_abiertas = self._repo_telemetria.listar_alertas(dispositivo_id=dev.id, solo_abiertas=True)
        for alerta in alertas_abiertas:
            if alerta.tipo_alerta == "PÉRDIDA_COMUNICACIÓN":
                self.marcar_recuperacion(alerta, dev.visto_por_ultima_vez)
                self._repo_telemetria.guardar_alerta(alerta)
                if self._publicador:
                    self._publicador.publicar_telemetria_en_vivo(
                        f"telemetria/alertas/{dev.device_uid.valor}",
                        AlertaMapper.to_dto(alerta).model_dump(mode="json"),
                    )

    def _enviar_avisos_pendientes(self) -> None:
        """Manda los correos de corte y de vuelta que falten. Lo que no sale se reintenta en la próxima vuelta (#322)."""
        if self._repo_avisos is None or self._notificador is None or not self._destinatarios:
            return
        for alerta in self._repo_avisos.listar_pendientes():
            dev = self._repo_dispositivos.obtener_por_id(alerta.dispositivo_id)
            if dev is None or alerta.id is None or alerta.aviso_correo is None:
                continue
            resultado = self._notificador.enviar_aviso_corte(alerta, dev, self._destinatarios)
            if resultado is ResultadoEnvioCorreo.ENVIADO:
                self._registrar_envio(self._repo_avisos, alerta, alerta.id, alerta.aviso_correo)
            elif self._logger:
                self._logger.warning(
                    "aviso_corte_pendiente",
                    dispositivo_id=dev.id,
                    aviso=alerta.aviso_correo.value,
                    motivo=resultado.value,
                )
            if resultado is ResultadoEnvioCorreo.SIN_SERVIDOR:
                return

    def _registrar_envio(
        self, repo: RepositorioAvisosCortePort, alerta: AlertaDispositivo, alerta_id: int, enviado: EstadoAvisoCorte
    ) -> None:
        registrado = repo.cambiar_estado(alerta_id, enviado, enviado.tras_enviar)
        if enviado is not EstadoAvisoCorte.CORTE_PENDIENTE:
            return
        if registrado:
            self._cooldown_notificaciones.registrar_notificacion(alerta.dispositivo_id, alerta.tipo_alerta)
        else:
            # El equipo volvió mientras salía el correo de corte: queda por avisar solo la vuelta.
            repo.cambiar_estado(alerta_id, EstadoAvisoCorte.CORTE_Y_VUELTA_PENDIENTE, EstadoAvisoCorte.VUELTA_PENDIENTE)

    def ejecutar(self, ahora: datetime | None = None) -> list[AlertaResponseDTO]:
        """Evalúa el SLA de los dispositivos activos y apaga los desactivados que figuren ONLINE."""
        momento_actual = ahora or ahora_utc()
        alertas_generadas: list[AlertaDispositivo] = []

        for dev in self._repo_dispositivos.listar():
            alerta = self._evaluar_dispositivo(dev, momento_actual)
            if alerta:
                alertas_generadas.append(alerta)

        if self._generar_alerta:
            self._enviar_avisos_pendientes()
        return [AlertaMapper.to_dto(a) for a in alertas_generadas]
