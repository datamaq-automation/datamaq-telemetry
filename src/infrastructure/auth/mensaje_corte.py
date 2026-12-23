"""src/infrastructure/auth/mensaje_corte.py — Correo interno de medidores sin comunicación, por gateway (#323)."""

from collections.abc import Sequence
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from src.domain.telemetria.entities import AlertaDispositivo, Dispositivo
from src.domain.telemetria.value_objects import EstadoAvisoCorte

_TITULOS = {
    EstadoAvisoCorte.CORTE_PENDIENTE: ("Medidor sin comunicación", "medidores sin comunicación"),
    EstadoAvisoCorte.VUELTA_PENDIENTE: (
        "[RESUELTA] Medidor volvió a transmitir",
        "medidores volvieron a transmitir",
    ),
    EstadoAvisoCorte.CORTE_Y_VUELTA_PENDIENTE: (
        "[RESUELTA] Medidor estuvo sin comunicación y volvió a transmitir",
        "medidores estuvieron sin comunicación y volvieron a transmitir",
    ),
}


def _nombre(dispositivo: Dispositivo) -> str:
    return " ".join(dispositivo.nombre.split())  # un salto de línea en el asunto haría fallar el envío


def _detalle(alerta: AlertaDispositivo) -> str:
    if alerta.aviso_correo is EstadoAvisoCorte.CORTE_PENDIENTE:
        return alerta.mensaje
    vuelta = alerta.observaciones or "Medidor volvió a transmitir"
    con_corte = alerta.aviso_correo is EstadoAvisoCorte.CORTE_Y_VUELTA_PENDIENTE
    return f"{alerta.mensaje}. {vuelta}" if con_corte else vuelta


def construir_mensaje_corte(
    avisos: Sequence[tuple[AlertaDispositivo, Dispositivo]], destinatarios: list[str], from_email: str
) -> EmailMessage:
    estado = avisos[0][0].aviso_correo or EstadoAvisoCorte.CORTE_PENDIENTE
    singular, plural = _TITULOS[estado]
    nombres = list(dict.fromkeys(_nombre(dev) for _, dev in avisos))
    prefijo = "" if estado is EstadoAvisoCorte.CORTE_PENDIENTE else "[RESUELTA] "
    titulo = singular if len(nombres) == 1 else f"{prefijo}{len(nombres)} {plural}"

    msg = EmailMessage()
    msg["Subject"] = f"{titulo} — {', '.join(nombres)}"
    msg["From"] = formataddr(("Datamaq Telemetry Alerting", from_email))
    msg["To"] = ", ".join(destinatarios)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="datamaq.com.ar")
    msg["Auto-Submitted"] = "auto-generated"
    lineas = "".join(f"- {_nombre(dev)}: {_detalle(alerta)}\n" for alerta, dev in avisos)
    msg.set_content(f"Gateway: {avisos[0][1].device_uid.valor}\n\n{lineas}")
    return msg
