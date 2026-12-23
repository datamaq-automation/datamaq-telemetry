"""src/domain/asistencia/conversacion.py — Conversación con el asistente automático o con una persona (#325)."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from src.domain.asistencia.guion import EstadoGuion
from src.domain.asistencia.value_objects import QuienAtiende

PLAZO_ABANDONO = timedelta(hours=24)


@dataclass(frozen=True)
class Conversacion:
    id: str
    usuario_id: str
    atiende: QuienAtiende
    actualizada_en: datetime
    caso_id: str | None = None
    guion: EstadoGuion | None = None
    cerrada_en: datetime | None = None

    def esta_abandonada(self, ahora: datetime) -> bool:
        """Solo caduca la que atiende el asistente: si contestó una persona, el cliente todavía puede responder."""
        return self.atiende is QuienAtiende.ASISTENTE and ahora - self.actualizada_en >= PLAZO_ABANDONO
