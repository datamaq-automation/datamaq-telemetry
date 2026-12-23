"""src/infrastructure/asistencia/aviso_correo.py — Aviso por correo de un caso nuevo (#321)."""

from collections.abc import Sequence

from src.domain.asistencia.ports import AvisoCasoPort
from src.domain.asistencia.value_objects import MotivoAsistencia, ResultadoAviso
from src.infrastructure.auth.email_service import SmtpEmailService

_MOTIVOS = {
    MotivoAsistencia.SIN_DATOS: "No llegan datos",
    MotivoAsistencia.MEDICION_DUDOSA: "Medición dudosa",
    MotivoAsistencia.ALARMA: "Alarma",
    MotivoAsistencia.USO_DE_LA_APP: "Uso de la app",
    MotivoAsistencia.OTRO: "Otro",
}


class AvisoCasoPorCorreo(AvisoCasoPort):
    def __init__(self, correo: SmtpEmailService, destinatarios: Sequence[str], url_app: str) -> None:
        self._correo = correo
        self._destinatarios = list(destinatarios)
        self._url_app = url_app.rstrip("/")

    def avisar(self, caso_id: str, planta_nombre: str, motivo: MotivoAsistencia) -> ResultadoAviso:
        if not self._destinatarios:
            return ResultadoAviso.SIN_CONFIGURAR
        planta = " ".join(planta_nombre.split())  # un salto de línea en el asunto haría fallar el envío
        cuerpo = (
            "Hay un caso nuevo de asistencia técnica.\n\n"
            f"Planta: {planta}\nMotivo: {_MOTIVOS[motivo]}\n\n"
            f"Verlo: {self._url_app}/asistencia/casos/{caso_id}\n"
        )
        enviado = self._correo.enviar_texto(
            self._destinatarios, f"Caso de asistencia: {planta}", cuerpo, "email_asistencia_caso"
        )
        return ResultadoAviso.ENVIADO if enviado else ResultadoAviso.FALLIDO
