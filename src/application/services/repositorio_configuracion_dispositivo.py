"""src/application/services/repositorio_configuracion_dispositivo.py — Caché en memoria de calibración TI para MQTT viva.

La carga desde la base se inyecta como `cargador` (callable): la capa de aplicación no importa infraestructura.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar


@dataclass(frozen=True)
class ConfiguracionCalibracionDispositivo:
    """Configuración de calibración de un medidor. Valores por defecto = neutros (sin inversión ni rotación)."""

    orden_fases: list[str] | str | None = None
    invertido: bool = False
    polaridad_ti: dict[str, bool] | None = None
    offsets_angulares: dict[str, float] | None = None
    ct_ratio: Decimal | float | None = None


Cargador = Callable[[str, int], ConfiguracionCalibracionDispositivo | None]


class RepositorioConfiguracionDispositivo:
    """Caché thread-safe con TTL: una sola carga por (medidor, intervalo TTL), sin SQL por mensaje MQTT."""

    _instancia_global: ClassVar[RepositorioConfiguracionDispositivo | None] = None
    _lock_global: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self, cargador: Cargador | None = None, ttl_segundos: float = 60.0) -> None:
        self._cargador = cargador
        self._ttl = ttl_segundos
        self._cache: dict[str, tuple[ConfiguracionCalibracionDispositivo, float]] = {}
        self._lock = threading.RLock()

    @classmethod
    def get_instancia_global(cls) -> RepositorioConfiguracionDispositivo:
        with cls._lock_global:
            if cls._instancia_global is None:
                cls._instancia_global = cls()
            return cls._instancia_global

    @classmethod
    def configurar_global(
        cls, cargador: Cargador | None, ttl_segundos: float = 60.0
    ) -> RepositorioConfiguracionDispositivo:
        with cls._lock_global:
            cls._instancia_global = cls(cargador, ttl_segundos)
            return cls._instancia_global

    @staticmethod
    def _clave(device_uid: str, medidor_id: int = 0) -> str:
        limpio = str(device_uid).replace(":", "").replace("-", "").replace(".", "").strip().upper()
        return limpio if medidor_id == 0 else f"{limpio}#{medidor_id}"

    def obtener_configuracion(self, device_uid: str, medidor_id: int = 0) -> ConfiguracionCalibracionDispositivo:
        clave = self._clave(device_uid, medidor_id)
        with self._lock:
            ahora = time.monotonic()
            entrada = self._cache.get(clave)
            if entrada is not None and ahora - entrada[1] < self._ttl:
                return entrada[0]
            config = ConfiguracionCalibracionDispositivo()
            if self._cargador is not None:
                try:
                    config = self._cargador(clave.split("#")[0], medidor_id) or config
                except Exception:
                    # Fallback seguro: valores neutros; se reintenta tras el TTL.
                    config = ConfiguracionCalibracionDispositivo()
            self._cache[clave] = (config, ahora)
            return config

    def fijar_configuracion(
        self, device_uid: str, config: ConfiguracionCalibracionDispositivo, medidor_id: int = 0
    ) -> None:
        with self._lock:
            self._cache[self._clave(device_uid, medidor_id)] = (config, time.monotonic())

    def invalidar(self, device_uid: str | None = None, medidor_id: int = 0) -> None:
        with self._lock:
            if device_uid is None:
                self._cache.clear()
            else:
                self._cache.pop(self._clave(device_uid, medidor_id), None)

    def limpiar_cache(self) -> None:
        self.invalidar()
