"""src/application/use_cases/ingesta/contador_produccion_automate.py — Conteo de producción del Automate (issue #291).

Guarda, por cada flanco de un canal de producción, el total acumulado hasta ese instante. El primer acumulado
del proceso se lee de la base: el conteo sigue tras un reinicio.
"""

import threading
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from src.domain.automate.entities import LecturaProduccionAutomate
from src.domain.automate.ports import RepositorioProduccionAutomatePort

if TYPE_CHECKING:
    from src.domain.automate.value_objects import FuenteEstadoAutomate


class ContadorProduccionAutomate:
    # Acumulado por (dispositivo, canal) en memoria del proceso. Se vacía con `limpiar()`.
    _acumulados: ClassVar[dict[tuple[str, int], int]] = {}
    _lock: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self, repo: RepositorioProduccionAutomatePort) -> None:
        self.repo = repo

    @classmethod
    def limpiar(cls) -> None:
        with cls._lock:
            cls._acumulados.clear()

    def registrar(
        self,
        dispositivo_id: str,
        canal: int,
        t_utc: datetime,
        confiable: bool,
        fuente: "FuenteEstadoAutomate",
        ahora: datetime,
    ) -> None:
        """Guarda el total acumulado hasta este flanco."""
        clave = (dispositivo_id, canal)
        acumulado = self._acumulado_actual(dispositivo_id, canal) + 1
        lectura = LecturaProduccionAutomate(
            dispositivo_id=dispositivo_id,
            canal=canal,
            t_utc=t_utc,
            acumulado=acumulado,
            fuente=fuente,
            recibido_en=ahora,
            hora_confiable=confiable,
        )
        with self._lock:
            if self.repo.guardar(lectura):
                self._acumulados[clave] = acumulado
            else:
                self._acumulados.pop(clave, None)  # la fila ya existía o falló: se vuelve a leer de la base

    def _acumulado_actual(self, dispositivo_id: str, canal: int) -> int:
        clave = (dispositivo_id, canal)
        with self._lock:
            if clave in self._acumulados:
                return self._acumulados[clave]
        base = self.repo.ultimo_acumulado(dispositivo_id, canal) or 0
        with self._lock:
            self._acumulados[clave] = base
        return base
