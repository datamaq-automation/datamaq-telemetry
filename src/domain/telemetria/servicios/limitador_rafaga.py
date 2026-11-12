"""src/domain/telemetria/servicios/limitador_rafaga.py — Tope de renovaciones de ráfaga por dispositivo (#92)."""

import re
from collections import deque
from typing import NamedTuple

VENTANA_SEGUNDOS_DEFECTO: float = 60.0
MAX_RENOVACIONES_DEFECTO: int = 2


def normalizar_uid_rafaga(uid: str) -> str:
    """Normaliza MAC / device_uid eliminando separadores y convirtiendo a mayúsculas."""
    return re.sub(r"[^A-Fa-f0-9]", "", uid).upper()


class ResultadoLimiteRafaga(NamedTuple):
    permitido: bool
    renovaciones_en_ventana: int


class LimitadorRafagaService:
    """Limita las renovaciones de ráfaga por dispositivo a N por ventana deslizante (D2: N=2, ventana=60s)."""

    def __init__(
        self,
        ventana_segundos: float = VENTANA_SEGUNDOS_DEFECTO,
        max_renovaciones: int = MAX_RENOVACIONES_DEFECTO,
    ) -> None:
        self.ventana_segundos = ventana_segundos
        self.max_renovaciones = max_renovaciones
        self._historial: dict[str, deque[float]] = {}

    def _purgar(self, uid: str, ahora_ts: float) -> deque[float]:
        cota = ahora_ts - self.ventana_segundos
        timestamps = self._historial.setdefault(uid, deque())
        while timestamps and timestamps[0] <= cota:
            timestamps.popleft()
        return timestamps

    def puede_renovar(self, device_uid: str, ahora_ts: float) -> bool:
        uid = normalizar_uid_rafaga(device_uid)
        timestamps = self._purgar(uid, ahora_ts)
        return len(timestamps) < self.max_renovaciones

    def registrar_renovacion(self, device_uid: str, ahora_ts: float) -> bool:
        """Registra la renovación si no superó el tope. Retorna True si fue permitida, False si se limitó."""
        uid = normalizar_uid_rafaga(device_uid)
        timestamps = self._purgar(uid, ahora_ts)
        if len(timestamps) >= self.max_renovaciones:
            return False
        timestamps.append(ahora_ts)
        return True

    def evaluar_y_registrar(self, device_uid: str, ahora_ts: float) -> ResultadoLimiteRafaga:
        uid = normalizar_uid_rafaga(device_uid)
        timestamps = self._purgar(uid, ahora_ts)
        if len(timestamps) >= self.max_renovaciones:
            return ResultadoLimiteRafaga(permitido=False, renovaciones_en_ventana=len(timestamps))
        timestamps.append(ahora_ts)
        return ResultadoLimiteRafaga(permitido=True, renovaciones_en_ventana=len(timestamps))

    def limpiar(self, device_uid: str | None = None) -> None:
        if device_uid is not None:
            self._historial.pop(normalizar_uid_rafaga(device_uid), None)
        else:
            self._historial.clear()
