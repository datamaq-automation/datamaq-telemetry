"""src/application/use_cases/enviar_avisos_corte.py — Correos de corte y de vuelta, uno por gateway (#322, #323)."""

from collections.abc import Sequence
from datetime import datetime

from src.domain.telemetria.entities import AlertaDispositivo, Dispositivo
from src.domain.telemetria.ports import LoggerPort, NotificadorAlertasPort, RepositorioTelemetriaPort
from src.domain.telemetria.ports_avisos import RepositorioAvisosCortePort
from src.domain.telemetria.services import CooldownNotificacionesAlertasService
from src.domain.telemetria.value_objects import EstadoAvisoCorte, ResultadoEnvioCorreo

TIPO_PERDIDA_COMUNICACION = "PÉRDIDA_COMUNICACIÓN"

Aviso = tuple[AlertaDispositivo, Dispositivo]


class EnviarAvisosCorte:
    """Manda lo pendiente. Lo que no sale queda pendiente para la próxima vuelta del monitor."""

    def __init__(
        self,
        repo_avisos: RepositorioAvisosCortePort,
        repo_telemetria: RepositorioTelemetriaPort,
        notificador: NotificadorAlertasPort,
        destinatarios: list[str],
        cooldown: CooldownNotificacionesAlertasService,
        espera_vuelta_s: float,
        logger: LoggerPort | None = None,
    ) -> None:
        self._repo_avisos = repo_avisos
        self._repo_telemetria = repo_telemetria
        self._notificador = notificador
        self._destinatarios = destinatarios
        self._cooldown = cooldown
        self._espera_vuelta_s = espera_vuelta_s
        self._logger = logger

    def ejecutar(self, dispositivos: Sequence[Dispositivo], ahora: datetime) -> None:
        for (uid, estado), avisos in self._agrupar(dispositivos).items():
            if estado is not EstadoAvisoCorte.CORTE_PENDIENTE and self._falta_volver(uid, avisos, dispositivos, ahora):
                continue
            resultado = self._notificador.enviar_aviso_corte(avisos, self._destinatarios)
            if resultado is ResultadoEnvioCorreo.ENVIADO:
                self._registrar_envio(avisos, estado)
            elif self._logger:
                self._logger.warning(
                    "aviso_corte_pendiente",
                    dispositivos=[dev.id for _, dev in avisos],
                    aviso=estado.value,
                    motivo=resultado.value,
                )
            if resultado is ResultadoEnvioCorreo.SIN_SERVIDOR:
                return

    def _agrupar(self, dispositivos: Sequence[Dispositivo]) -> dict[tuple[str, EstadoAvisoCorte], list[Aviso]]:
        por_id = {dev.id: dev for dev in dispositivos}
        grupos: dict[tuple[str, EstadoAvisoCorte], list[Aviso]] = {}
        for alerta in self._repo_avisos.listar_pendientes():
            dev = por_id.get(alerta.dispositivo_id)
            if dev is not None and alerta.aviso_correo is not None:
                grupos.setdefault((dev.device_uid.valor, alerta.aviso_correo), []).append((alerta, dev))
        return grupos

    def _falta_volver(
        self, uid: str, avisos: Sequence[Aviso], dispositivos: Sequence[Dispositivo], ahora: datetime
    ) -> bool:
        """Espera a los demás equipos del gateway para avisar la vuelta una sola vez, pero no indefinidamente."""
        vueltas = [alerta.resuelta_en for alerta, _ in avisos if alerta.resuelta_en is not None]
        if not vueltas or (ahora - min(vueltas)).total_seconds() >= self._espera_vuelta_s:
            return False
        ya_volvieron = {dev.id for _, dev in avisos}
        return any(
            alerta.tipo_alerta == TIPO_PERDIDA_COMUNICACION
            for dev in dispositivos
            if dev.device_uid.valor == uid and dev.esta_activo and dev.id not in ya_volvieron
            for alerta in self._repo_telemetria.listar_alertas(dispositivo_id=dev.id, solo_abiertas=True)
        )

    def _registrar_envio(self, avisos: Sequence[Aviso], enviado: EstadoAvisoCorte) -> None:
        for alerta, _ in avisos:
            if alerta.id is None:
                continue
            self._repo_avisos.cambiar_estado(alerta.id, enviado, enviado.tras_enviar)
            if enviado is EstadoAvisoCorte.CORTE_PENDIENTE:
                self._cooldown.registrar_notificacion(alerta.dispositivo_id, alerta.tipo_alerta)
