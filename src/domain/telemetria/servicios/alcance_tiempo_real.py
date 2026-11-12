"""src/domain/telemetria/servicios/alcance_tiempo_real.py — A qué medidores renovar el modo de tiempo real.

El modo de tiempo real (`realtime_sync_mode`) solo sirve para quien está mirando en vivo.
Bajo D1 (corte duro defensivo) y D3 (#92), la ráfaga se renueva exclusivamente para los medidores
a los que el cliente WebSocket se suscribe explícitamente, y solo si el medidor publicó hace poco
(`VENTANA_RECEPCION_RECIENTE_S`).
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from src.domain.telemetria.servicios.limitador_rafaga import normalizar_uid_rafaga

VENTANA_RECEPCION_RECIENTE_S: int = 600
"""`visto_por_ultima_vez` se actualiza como mucho cada 60 s mientras el medidor publica: 10 min es margen de sobra."""


@dataclass(frozen=True)
class AlcanceTiempoReal:
    """Dispositivos específicos cuyos medidores alguien está mirando en vivo."""

    dispositivos: frozenset[str] = field(default_factory=frozenset)

    @property
    def vacio(self) -> bool:
        return len(self.dispositivos) == 0

    def cubre(self, otro: "AlcanceTiempoReal") -> bool:
        return otro.dispositivos <= self.dispositivos

    def __contains__(self, uid: str) -> bool:
        return normalizar_uid_rafaga(uid) in self.dispositivos


def alcance_de_suscripciones(suscripciones: Iterable[Iterable[str]]) -> AlcanceTiempoReal:
    """Genera el alcance a partir de listas o conjuntos de UIDs suscriptos por conexión."""
    uids: set[str] = set()
    for coleccion in suscripciones:
        for uid in coleccion:
            if uid:
                uids.add(normalizar_uid_rafaga(uid))
    return AlcanceTiempoReal(dispositivos=frozenset(uids))


def alcance_de_clientes(clientes: Iterable[Any]) -> AlcanceTiempoReal:
    """Genera el alcance a partir de clientes WebSocket conectados.

    Bajo D1 (corte duro defensivo), conexiones sin suscripción explícita no aportan
    ningún dispositivo al alcance.
    """
    suscripciones: list[Iterable[str]] = []
    for cliente in clientes:
        if hasattr(cliente, "suscripciones"):
            suscripciones.append(cliente.suscripciones)
        elif isinstance(cliente, (set, list, tuple, frozenset)) and cliente:
            primero = next(iter(cliente))
            if isinstance(primero, str):
                suscripciones.append(cliente)
    return alcance_de_suscripciones(suscripciones)


def publico_recientemente(
    visto_por_ultima_vez: datetime | None,
    ahora: datetime,
    ventana_s: int = VENTANA_RECEPCION_RECIENTE_S,
) -> bool:
    if visto_por_ultima_vez is None:
        return False
    return (ahora - visto_por_ultima_vez).total_seconds() <= ventana_s
