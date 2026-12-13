"""src/application/services/energia_potencia_corregida.py — Energía del medidor derivada de la potencia corregida (#93).

Opt-in por dispositivo: solo los medidores declarados con `energia_desde_potencia_corregida: true` en
`data/organizaciones.yml` derivan la energía de su potencia corregida. Para el resto, el caso de uso sigue guardando el
contador del medidor, sin cambios. La corrección angular no basta para activarlo: el Trafo 1 (364) la tiene y su
contador es el correcto (datamaq#91).

Con el flag, la energía de las filas nuevas se integra a partir de la potencia corregida (regla trapezoidal entre
muestras consecutivas) y se ancla a la última fila guardada, para no dar saltos.

Hueco de conexión: entre dos muestras separadas más que `tope_hueco_s` no se integra nada. El tramo entre la última
fila guardada y la primera muestra después de un reinicio tampoco se integra; ese límite se documenta en el Issue #93.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from src.domain.telemetria.entities import AcumuladoEnergia, Dispositivo
from src.domain.telemetria.ports import RepositorioTelemetriaPort
from src.domain.telemetria.value_objects import EnergiaActiva

# Un período de 300 s más margen: un equipo que publica cada 5 minutos con la hora en :00/:01 deja intervalos de 301 s (#599).
TOPE_HUECO_S = 310.0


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
    """Acumula energía activa por dispositivo opt-in a partir de muestras de potencia corregida.

    `ancla(dispositivo_id)` devuelve el último valor de energía guardado (kWh) o None si no hay ninguno. Se consulta
    una vez, con la primera muestra del dispositivo, y después la energía avanza solo con la integral.
    `dispositivos_opt_in` lista los `dispositivo_id` que derivan energía; los demás no se tocan.
    """

    def __init__(
        self,
        ancla: Callable[[str], float | None],
        dispositivos_opt_in: frozenset[str] = frozenset(),
        tope_hueco_s: float = TOPE_HUECO_S,
    ) -> None:
        self._ancla = ancla
        self._opt_in = dispositivos_opt_in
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

    def registrar_si_opt_in(self, dispositivo: Dispositivo, t: datetime, p_w: float) -> None:
        """Integra la muestra solo si el dispositivo está declarado para derivar energía."""
        if dispositivo.id in self._opt_in:
            self.registrar_potencia(dispositivo.id, t, p_w)

    def aplicar(self, dispositivo: Dispositivo, acumulado: AcumuladoEnergia) -> AcumuladoEnergia:
        """Reemplaza la energía neta del contador por la derivada si el dispositivo está declarado; si no, la deja."""
        if dispositivo.id not in self._opt_in:
            return acumulado
        kwh = self.energia_kwh(dispositivo.id)
        if kwh is None:
            return acumulado
        return replace(acumulado, energia_activa_neta=EnergiaActiva(kwh=kwh))


# Estado de proceso: la ingesta crea un caso de uso por mensaje MQTT, así que la integración tiene que vivir fuera de
# la instancia para sobrevivir de un mensaje al siguiente. Se configura una vez al arrancar (mqtt_listener).
_integrador_compartido: IntegradorEnergiaPotenciaCorregida = IntegradorEnergiaPotenciaCorregida(
    ancla=lambda _dispositivo_id: None
)


def configurar_integrador_compartido(ancla: Callable[[str], float | None], opt_in: frozenset[str]) -> None:
    """Fija el integrador de proceso con su ancla y los dispositivos opt-in. Sin opt-in, no hay derivación."""
    global _integrador_compartido
    _integrador_compartido = IntegradorEnergiaPotenciaCorregida(ancla=ancla, dispositivos_opt_in=opt_in)


def integrador_compartido() -> IntegradorEnergiaPotenciaCorregida:
    return _integrador_compartido
