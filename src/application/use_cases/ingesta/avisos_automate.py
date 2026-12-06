"""src/application/use_cases/ingesta/avisos_automate.py — Avisos acotados de la ingesta del Automate (#540).

Nada de lo que publica el equipo se descarta en silencio, pero llega cada pocos segundos: cada aviso sale a lo
sumo una vez por ventana e informa cuántos se callaron. Nunca se registran valores del payload (puede traer
datos de red o correos): solo nombres de claves con forma de identificador.
"""

import re
import threading
import time
from collections.abc import Callable
from typing import Any

from src.domain.telemetria.ports import LoggerPort

VENTANA_AVISO_S = 600.0
_MAX_CLAVES_RECORDADAS = 1000
_MAX_CAMPOS = 10
_NOMBRE_SEGURO = re.compile(r"[A-Za-z_]{1,24}")


class LimitadorAvisos:
    def __init__(self, ventana_s: float = VENTANA_AVISO_S, reloj: Callable[[], float] = time.monotonic) -> None:
        self.ventana_s = ventana_s
        self._reloj = reloj
        self._vistos: dict[tuple[str, ...], tuple[float, int]] = {}
        self._lock = threading.Lock()

    def avisar(self, logger: LoggerPort | None, evento: str, clave: tuple[str, ...], **campos: Any) -> None:
        if logger is None:
            return
        ahora = self._reloj()
        with self._lock:
            if len(self._vistos) >= _MAX_CLAVES_RECORDADAS:
                self._vistos.clear()
            previo = self._vistos.get((evento, *clave))
            if previo is not None and ahora - previo[0] < self.ventana_s:
                self._vistos[(evento, *clave)] = (previo[0], previo[1] + 1)
                return
            self._vistos[(evento, *clave)] = (ahora, 0)
        logger.warning(evento, omitidos=previo[1] if previo else 0, **campos)

    def limpiar(self) -> None:
        with self._lock:
            self._vistos.clear()


AVISOS = LimitadorAvisos()


def campos_seguros(payload: Any) -> list[str]:
    """Nombres de las claves de primer nivel que se pueden registrar. Nunca valores."""
    items = payload if isinstance(payload, list) else [payload]
    claves = {str(k) for item in items if isinstance(item, dict) for k in item}
    return sorted(k for k in claves if _NOMBRE_SEGURO.fullmatch(k))[:_MAX_CAMPOS]
