"""src/infrastructure/auth/mensaje_ti.py — Correo interno de alarmas de TI de un equipo (#327)."""

from collections.abc import Callable, Sequence

from src.application.use_cases.monitorear_salud_dispositivos import formatear_fecha_hora_ba
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.ports_avisos import CorreoAlarmasTIPort
from src.domain.telemetria.servicios.episodios_ti import EpisodioTI
from src.domain.telemetria.value_objects import ResultadoEnvioCorreo
from src.infrastructure.auth.email_service import SmtpEmailService

_NOMBRES = {
    "TI_INVERTIDO": "TI invertido",
    "TI_DESCONECTADO": "TI desconectado",
    "TIS_EN_MISMA_FASE": "TIs en la misma fase",
    "CRUCE_TI_FASE": "Cruce de TI y fase",
    "POTENCIA_NEGATIVA": "Potencia negativa",
}


def _linea(episodio: EpisodioTI) -> str:
    hora, dia = formatear_fecha_hora_ba(episodio.desde)
    veces = "1 vez" if episodio.aperturas == 1 else f"{episodio.aperturas} veces"
    estado = "Sigue abierta"
    if episodio.hasta is not None:
        cierre, dia_cierre = formatear_fecha_hora_ba(episodio.hasta)
        estado = f"Se cerró a las {cierre} del {dia_cierre}, puede volver"
    return f"- {_NOMBRES[episodio.tipo]}: desde las {hora} del {dia}. Se abrió {veces}. {estado}.\n"


class CorreoAlarmasTI(CorreoAlarmasTIPort):
    def __init__(
        self,
        correo: SmtpEmailService,
        destinatarios: list[str],
        url_app: str,
        nombre_planta: Callable[[str], str],
    ) -> None:
        self._correo = correo
        self._destinatarios = destinatarios
        self._url_app = url_app.rstrip("/")
        self._nombre_planta = nombre_planta

    def enviar(self, dispositivo: Dispositivo, episodios: Sequence[EpisodioTI]) -> ResultadoEnvioCorreo:
        nombre = " ".join(dispositivo.nombre.split())  # un salto de línea en el asunto haría fallar el envío
        planta, enlace = "sin planta", f"{self._url_app}/dispositivos"
        if dispositivo.planta_id:
            planta = " ".join(self._nombre_planta(dispositivo.planta_id).split())
            enlace = f"{self._url_app}/plantas/{dispositivo.planta_id}/dispositivos/{dispositivo.id}"
        cuerpo = (
            f"Equipo: {nombre} ({dispositivo.device_uid.valor})\nPlanta: {planta}\n\n"
            f"{''.join(_linea(e) for e in episodios)}\nVerlo: {enlace}\n\nAviso interno de DataMaq.\n"
        )
        return self._correo.entregar_texto(
            self._destinatarios, f"Alarmas de TI — {nombre} ({planta})", cuerpo, "email_alarmas_ti"
        )
