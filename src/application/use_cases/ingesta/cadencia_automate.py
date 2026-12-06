"""src/application/use_cases/ingesta/cadencia_automate.py — Cadencia de pulsos y control de `seq` del Automate."""

import threading
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from src.domain.disponibilidad.value_objects import EstadoMaquina


class CalculadorCadenciaProduccionService:
    """Calcula impulsos por minuto (PPM) en ventana deslizante de 60 segundos."""

    def __init__(self, umbral_marcha_ppm: float = 30.0, ventana_segundos: int = 60) -> None:
        self.umbral_marcha_ppm = umbral_marcha_ppm
        self.ventana_segundos = ventana_segundos
        self._historial_impulsos: dict[str, list[datetime]] = {}
        self._lock = threading.Lock()

    def registrar_impulso(self, device_id: str, timestamp: datetime | None = None) -> float:
        ts = timestamp or datetime.now(timezone.utc)
        limite = ts - timedelta(seconds=self.ventana_segundos)

        with self._lock:
            if device_id not in self._historial_impulsos:
                self._historial_impulsos[device_id] = []

            # Filtrar impulsos viejos fuera de la ventana
            recientes = [t for t in self._historial_impulsos[device_id] if t >= limite]
            recientes.append(ts)
            self._historial_impulsos[device_id] = recientes

            # Frecuencia en la ventana
            count = len(recientes)
            return float(count)

    def determinar_estado(self, ppm: float) -> str:
        if ppm >= self.umbral_marcha_ppm:
            return EstadoMaquina.MARCHA.value
        return EstadoMaquina.PARADA.value


class ControlSecuencia:
    """Cuenta los mensajes que faltaron según el `seq` del equipo. Un mensaje atrasado (datalogger) no retrocede el contador."""

    def __init__(self) -> None:
        self._ultimo: dict[str, int] = {}
        self._perdidos: defaultdict[str, int] = defaultdict(int)

    def registrar(self, dispositivo_id: str, seq: int) -> int:
        """Devuelve cuántos mensajes faltan desde el último `seq` visto de ese equipo."""
        ultimo = self._ultimo.get(dispositivo_id)
        if ultimo is not None and seq <= ultimo:
            return 0
        faltantes = 0 if ultimo is None else seq - ultimo - 1
        self._ultimo[dispositivo_id] = seq
        self._perdidos[dispositivo_id] += faltantes
        return faltantes

    def perdidos(self, dispositivo_id: str) -> int:
        return self._perdidos.get(dispositivo_id, 0)
