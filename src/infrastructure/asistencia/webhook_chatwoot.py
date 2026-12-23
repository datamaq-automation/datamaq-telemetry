"""src/infrastructure/asistencia/webhook_chatwoot.py — Firma y contenido de los webhooks de Chatwoot v4.21.0 (#325)."""

import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any

VENTANA_S = 300


@dataclass(frozen=True)
class Novedad:
    """`estado`: solo en un cambio de estado, para reconocer los que hizo este servidor."""

    numero: int
    estado: str | None = None


def firma_valida(secreto: str, cuerpo: bytes, firma: str, momento: str, ahora: float) -> bool:
    if not (momento.isascii() and momento.isdigit() and len(momento) <= 12) or abs(ahora - int(momento)) > VENTANA_S:
        return False
    esperada = hmac.new(secreto.strip().encode(), momento.encode() + b"." + cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={esperada}".encode(), firma.encode())


def leer_novedad(cuerpo: bytes) -> Novedad | None:
    """None si no hay nada para traer.

    También llegan los mensajes del cliente y del asistente, las notas internas y «está escribiendo». El contenido no se
    usa: solo dice qué conversación releer.
    """
    try:
        datos = json.loads(cuerpo)
    except ValueError:
        return None
    if not isinstance(datos, dict):
        return None
    if datos.get("event") in ("message_created", "message_updated"):
        return Novedad(numero) if _de_una_persona(datos) and (numero := _numero(datos.get("conversation"))) else None
    if datos.get("event") == "conversation_status_changed" and (numero := _numero(datos)):
        return Novedad(numero, str(datos.get("status")))
    return None


def _de_una_persona(datos: dict[str, Any]) -> bool:
    autor = datos.get("sender")
    es_persona = isinstance(autor, dict) and autor.get("type") == "user"
    return es_persona and datos.get("message_type") == "outgoing" and datos.get("private") is False


def _numero(conversacion: Any) -> int | None:
    numero = conversacion.get("id") if isinstance(conversacion, dict) else None
    return numero if isinstance(numero, int) and not isinstance(numero, bool) and numero > 0 else None
