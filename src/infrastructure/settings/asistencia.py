"""src/infrastructure/settings/asistencia.py — Ajustes de la asistencia técnica (#321, #325)."""

from pydantic_settings import BaseSettings


class AjustesAsistencia(BaseSettings):
    ASISTENCIA_EMAIL_DESTINATARIOS: str = ""
    """Destinatarios internos (separados por coma) del aviso de casos de asistencia (#321). Vacío: no se avisa."""
    # Bandeja API de Chatwoot desde donde se contestan los casos (#325). El identificador es una credencial.
    ASISTENCIA_CHATWOOT_URL: str = ""
    ASISTENCIA_CHATWOOT_INBOX: str = ""
    # Secreto con el que esa bandeja firma sus webhooks (credencial).
    ASISTENCIA_CHATWOOT_WEBHOOK_SECRET: str = ""
    # Asistente automático: número de cuenta y token del Agent Bot (credencial). Si falta uno, no hay asistente.
    ASISTENCIA_CHATWOOT_CUENTA: str = ""
    ASISTENCIA_CHATWOOT_BOT_TOKEN: str = ""
    # Correo al cliente cuando no leyó la respuesta: `apagado`, `internos` (solo a ASISTENCIA_EMAIL_DESTINATARIOS) o
    # `clientes` (a cualquiera, y solo si FRONTEND_URL es la app de producción). Otro valor equivale a `apagado`.
    ASISTENCIA_CORREO_CLIENTE: str = "apagado"

    @property
    def asistencia_internos(self) -> list[str]:
        return [d.strip() for d in self.ASISTENCIA_EMAIL_DESTINATARIOS.split(",") if d.strip()]

    @property
    def asistencia_responde(self) -> bool:
        """Si el cliente puede escribir en sus casos. Si falta un dato de Chatwoot, no."""
        datos = (
            self.ASISTENCIA_CHATWOOT_URL,
            self.ASISTENCIA_CHATWOOT_INBOX,
            self.ASISTENCIA_CHATWOOT_WEBHOOK_SECRET,
        )
        return all(dato.strip() for dato in datos)

    @property
    def asistencia_con_asistente(self) -> bool:
        completo = self.ASISTENCIA_CHATWOOT_CUENTA.strip() and self.ASISTENCIA_CHATWOOT_BOT_TOKEN.strip()
        return self.asistencia_responde and bool(completo)
