"""src/application/services/monitor_lag_telemetria.py.

Servicio en memoria thread-safe para computar y monitorear el lag de telemetría
(diferencia temporal entre recorded_at de la muestra y hora de recepción en el servidor).
Permite detectar en tiempo real si un dispositivo está transmitiendo en directo o
descargando un búfer histórico acumulado por intermitencia de red (Épico #201).
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

# Umbral por defecto para considerar que una telemetría llega con lag crítico (15 min)
UMBRAL_LAG_ADVERTENCIA_SEGUNDOS = 900.0

# Ventana para mantener dispositivos en el resumen de salud (2 horas)
VENTANA_CADUCIDAD_ESTADO_SEGUNDOS = 7200.0


class MonitorLagTelemetriaService:
    """Mantiene en memoria el estado reciente de latencia y lag de transmisión por equipo."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lags: dict[str, dict[str, Any]] = {}

    def registrar_muestra(
        self,
        dispositivo_id: str,
        device_uid: str,
        recorded_at: datetime,
        hora_recepcion: datetime | None = None,
    ) -> float:
        """Calcula y almacena el lag temporal de una muestra recibida. Retorna el lag en segundos."""
        uid_norm = device_uid.replace(":", "").replace("-", "").upper()
        ahora = hora_recepcion or datetime.now(timezone.utc)
        rec_utc = recorded_at if recorded_at.tzinfo else recorded_at.replace(tzinfo=timezone.utc)
        ahora_utc = ahora if ahora.tzinfo else ahora.replace(tzinfo=timezone.utc)

        lag_segundos = max(0.0, (ahora_utc - rec_utc).total_seconds())

        with self._lock:
            self._lags[uid_norm] = {
                "dispositivo_id": dispositivo_id,
                "device_uid": uid_norm,
                "lag_segundos": lag_segundos,
                "recorded_at": rec_utc.isoformat(),
                "recibido_en": ahora_utc.isoformat(),
                "actualizado_en_ts": ahora_utc.timestamp(),
            }

        return lag_segundos

    def obtener_lag_dispositivo(self, device_uid: str) -> float | None:
        """Retorna el último lag registrado en segundos para un dispositivo puntual."""
        uid_norm = device_uid.replace(":", "").replace("-", "").upper()
        with self._lock:
            info = self._lags.get(uid_norm)
            return info["lag_segundos"] if info else None

    def dispositivos_con_lag_critico(
        self,
        umbral_segundos: float = UMBRAL_LAG_ADVERTENCIA_SEGUNDOS,
        ventana_caducidad_segundos: float = VENTANA_CADUCIDAD_ESTADO_SEGUNDOS,
        ahora: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Retorna la lista de dispositivos cuyo último paquete superó el umbral de advertencia."""
        ref_dt = ahora or datetime.now(timezone.utc)
        ref_utc = ref_dt if ref_dt.tzinfo else ref_dt.replace(tzinfo=timezone.utc)
        ahora_ts = ref_utc.timestamp()
        resultado = []

        with self._lock:
            for uid, info in self._lags.items():
                if ahora_ts - info.get("actualizado_en_ts", 0) <= ventana_caducidad_segundos:
                    if info.get("lag_segundos", 0) >= umbral_segundos:
                        resultado.append(
                            {
                                "device_uid": uid,
                                "dispositivo_id": info.get("dispositivo_id"),
                                "lag_segundos": round(info.get("lag_segundos", 0), 1),
                                "recorded_at": info.get("recorded_at"),
                                "recibido_en": info.get("recibido_en"),
                            }
                        )

        return sorted(resultado, key=lambda x: x["lag_segundos"], reverse=True)

    def obtener_resumen_salud(
        self,
        umbral_segundos: float = UMBRAL_LAG_ADVERTENCIA_SEGUNDOS,
        ahora: datetime | None = None,
    ) -> dict[str, Any]:
        """Genera el payload consolidado de métricas de lag para la sonda /health/ready."""
        criticos = self.dispositivos_con_lag_critico(umbral_segundos=umbral_segundos, ahora=ahora)
        ahora_ts = (ahora or datetime.now(timezone.utc)).timestamp()
        with self._lock:
            max_lag = max((info.get("lag_segundos", 0.0) for info in self._lags.values()), default=0.0)
            reportando = sum(
                ahora_ts - info["actualizado_en_ts"] <= VENTANA_CADUCIDAD_ESTADO_SEGUNDOS
                for info in self._lags.values()
            )

        return {
            "dispositivos_reportando": reportando,
            "dispositivos_con_lag": len(criticos),
            "lag_maximo_segundos": round(max_lag, 1),
            "umbral_advertencia_segundos": umbral_segundos,
            "dispositivos_afectados": [d["device_uid"] for d in criticos[:10]],
        }

    def limpiar_para_tests(self) -> None:
        """Restablece el estado interno en memoria (utilizado exclusivamente en tests)."""
        with self._lock:
            self._lags.clear()


# Instancia singleton compartida en el runtime de la aplicación
_monitor_lag_global: MonitorLagTelemetriaService | None = None
_lock_singleton = threading.Lock()


def get_monitor_lag_telemetria() -> MonitorLagTelemetriaService:
    """Retorna la instancia global del monitor de lag de telemetría."""
    global _monitor_lag_global
    if _monitor_lag_global is None:
        with _lock_singleton:
            if _monitor_lag_global is None:
                _monitor_lag_global = MonitorLagTelemetriaService()
    return _monitor_lag_global
