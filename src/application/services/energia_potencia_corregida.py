"""src/application/services/energia_potencia_corregida.py — Energía del medidor derivada de la potencia corregida (#93).

El contador del medidor del Trafo 2 integra el canal R cruzado y baja con la planta parada. Con corrección angular
distinta de cero, la energía de las filas nuevas se integra a partir de la potencia ya corregida (regla trapezoidal
entre muestras consecutivas) y se ancla a la última fila guardada, para no dar saltos. Con corrección nula o ausente,
el caso de uso sigue guardando el contador sin cambios.

Hueco de conexión: entre dos muestras separadas más que `tope_hueco_s` no se integra nada. Así no se cuentan horas sin
datos. El tramo entre la última fila guardada y la primera muestra después de un reinicio tampoco se integra; ese
límite se documenta en el Issue #93.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from src.domain.telemetria.entities import AcumuladoEnergia, Dispositivo
from src.domain.telemetria.ports import RepositorioTelemetriaPort
from src.domain.telemetria.value_objects import EnergiaActiva

TOPE_HUECO_S = 300.0


def tiene_correccion_angular(correccion_angular_fases: str | None) -> bool:
    """True si alguna fase tiene corrección angular distinta de cero (p. ej. `R:-60,S:0`)."""
    if not correccion_angular_fases:
        return False
    for item in correccion_angular_fases.split(","):
        if ":" not in item:
            continue
        _, valor = item.split(":", 1)
        try:
            if float(valor.strip()) != 0.0:
                return True
        except ValueError:
            continue
    return False


def ultima_energia_kwh(repo_telemetria: RepositorioTelemetriaPort, dispositivo_id: str) -> float | None:
    """Energía neta (kWh) de la última fila guardada del dispositivo, o None si no hay."""
    filas = repo_telemetria.listar_energias(dispositivo_id, limite=1)
    if not filas or filas[0].energia_activa_neta is None:
        return None
    return filas[0].energia_activa_neta.kwh


@dataclass
class _EstadoIntegracion:
    energia_kwh: float
    t_prev: datetime
    p_prev_w: float


class IntegradorEnergiaPotenciaCorregida:
    """Acumula energía activa por dispositivo a partir de muestras de potencia corregida.

    `ancla(dispositivo_id)` devuelve el último valor de energía guardado (kWh) o None si no hay ninguno. Se consulta
    una vez, con la primera muestra del dispositivo, y después la energía avanza solo con la integral.
    """

    def __init__(self, ancla: Callable[[str], float | None], tope_hueco_s: float = TOPE_HUECO_S) -> None:
        self._ancla = ancla
        self._tope_hueco_s = tope_hueco_s
        self._estado: dict[str, _EstadoIntegracion] = {}
        self._lock = threading.Lock()

    @staticmethod
    def paso_kwh(
        t_prev: datetime, p_prev_w: float, t: datetime, p_w: float, tope_hueco_s: float = TOPE_HUECO_S
    ) -> float:
        """Energía (kWh) del intervalo [t_prev, t] por regla trapezoidal. Cero si el hueco supera el tope."""
        dt_s = (t - t_prev).total_seconds()
        if dt_s <= 0 or dt_s > tope_hueco_s:
            return 0.0
        return (p_prev_w + p_w) / 2.0 * dt_s / 3600.0 / 1000.0

    def registrar_potencia(self, dispositivo_id: str, t: datetime, p_w: float) -> None:
        with self._lock:
            estado = self._estado.get(dispositivo_id)
            if estado is None:
                ancla = self._ancla(dispositivo_id)
                if ancla is None:
                    return
                self._estado[dispositivo_id] = _EstadoIntegracion(energia_kwh=ancla, t_prev=t, p_prev_w=p_w)
                return
            estado.energia_kwh += self.paso_kwh(estado.t_prev, estado.p_prev_w, t, p_w, self._tope_hueco_s)
            estado.t_prev = t
            estado.p_prev_w = p_w

    def energia_kwh(self, dispositivo_id: str) -> float | None:
        with self._lock:
            estado = self._estado.get(dispositivo_id)
            return estado.energia_kwh if estado is not None else None

    def registrar_si_corregido(self, dispositivo: Dispositivo, t: datetime, p_w: float) -> None:
        """Integra la muestra solo si el dispositivo tiene corrección angular distinta de cero."""
        if tiene_correccion_angular(dispositivo.correccion_angular_fases):
            self.registrar_potencia(dispositivo.id, t, p_w)

    def aplicar(self, dispositivo: Dispositivo, acumulado: AcumuladoEnergia) -> AcumuladoEnergia:
        """Reemplaza la energía neta del contador por la derivada, si corresponde. Si no, devuelve el acumulado igual."""
        if not tiene_correccion_angular(dispositivo.correccion_angular_fases):
            return acumulado
        kwh = self.energia_kwh(dispositivo.id)
        if kwh is None:
            return acumulado
        return replace(acumulado, energia_activa_neta=EnergiaActiva(kwh=kwh))
