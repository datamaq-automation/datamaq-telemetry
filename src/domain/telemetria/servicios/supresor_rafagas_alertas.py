"""src/domain/telemetria/servicios/supresor_rafagas_alertas.py."""

import threading
from datetime import datetime, timezone

from src.domain.telemetria.value_objects import SeveridadAlerta

_RANGO_SEVERIDAD = {SeveridadAlerta.INFO: 0, SeveridadAlerta.WARNING: 1, SeveridadAlerta.CRITICAL: 2}


class SupresorRafagasAlertasService:
    """Detección por flanco con ventana de enfriamiento para el log de alertas de calidad (#87).

    Por (dispositivo, tipo de perturbación) se emite en la primera ocurrencia, ante un agravamiento de
    severidad o al vencer la ventana (1 h por defecto); las repeticiones idénticas dentro de la ventana se silencian.
    """

    def __init__(self, cooldown_segundos: float = 3600.0) -> None:
        self.cooldown_segundos = cooldown_segundos
        self._ultimas: dict[tuple[str, str], tuple[datetime, int]] = {}
        self._lock = threading.Lock()

    def debe_emitir(
        self,
        dispositivo_id: str,
        tipo_alerta: str,
        severidad: SeveridadAlerta,
        ahora: datetime | None = None,
    ) -> bool:
        momento = ahora or datetime.now(timezone.utc)
        rango = _RANGO_SEVERIDAD[severidad]
        clave = (dispositivo_id, tipo_alerta)
        with self._lock:
            previa = self._ultimas.get(clave)
            if previa is not None:
                instante, rango_previo = previa
                vigente = (momento - instante).total_seconds() < self.cooldown_segundos
                if vigente and rango <= rango_previo:
                    return False
            self._ultimas[clave] = (momento, rango)
            return True

    def limpiar(self) -> None:
        with self._lock:
            self._ultimas.clear()
