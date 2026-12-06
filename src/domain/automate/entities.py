"""src/domain/automate/entities.py — Cambio de estado de una entrada digital del autómata (issue #289).

Se guarda solo el primer estado observado y cada flanco, no cada mensaje periódico con el mismo nivel:
la tabla es la verdad de terreno de los arranques y las paradas de un contactor.
"""

from dataclasses import dataclass
from datetime import datetime

from src.domain.automate.value_objects import FuenteEstadoAutomate, OrigenTransicionConectividad
from src.domain.cargas.value_objects import CANAL_AUTOMATE_MAX, CANAL_AUTOMATE_MIN
from src.domain.telemetria.value_objects import EstadoDispositivo


@dataclass(frozen=True)
class EstadoEntradaAutomate:
    dispositivo_id: str
    canal: int
    valor: bool
    t_utc: datetime
    fuente: FuenteEstadoAutomate
    recibido_en: datetime
    seq: int | None = None
    desvio_reloj: bool = False
    # False si el equipo mandó la hora sin zona y se interpretó en AUTOMATE_TZ (issue #291).
    hora_confiable: bool = True

    def __post_init__(self) -> None:
        if not CANAL_AUTOMATE_MIN <= self.canal <= CANAL_AUTOMATE_MAX:
            raise ValueError(f"El canal debe estar entre {CANAL_AUTOMATE_MIN} y {CANAL_AUTOMATE_MAX}.")
        if self.t_utc.tzinfo is None or self.recibido_en.tzinfo is None:
            raise ValueError("Las marcas de tiempo del estado deben ser UTC con zona horaria.")


@dataclass(frozen=True)
class LecturaProduccionAutomate:
    """Un conteo de producción: un flanco de un canal de producción, con el total acumulado hasta ese instante."""

    dispositivo_id: str
    canal: int
    t_utc: datetime
    acumulado: int
    fuente: FuenteEstadoAutomate
    recibido_en: datetime
    hora_confiable: bool = True

    def __post_init__(self) -> None:
        if self.acumulado < 0:
            raise ValueError("El acumulado de producción no puede ser negativo.")
        if self.t_utc.tzinfo is None:
            raise ValueError("La marca de tiempo de producción debe ser UTC con zona horaria.")


@dataclass(frozen=True)
class LecturaVariableAutomate:
    """Valor crudo de una variable del diagrama recibido por `data/up/v1` (#540, #546).

    La producción se deriva de estas filas al consultarlas: no depende del orden de llegada ni de la memoria
    del proceso.
    """

    dispositivo_id: str
    variable_id: int
    t_utc: datetime
    valor: float
    recibido_en: datetime
    hora_confiable: bool = True

    def __post_init__(self) -> None:
        if self.t_utc.tzinfo is None or self.recibido_en.tzinfo is None:
            raise ValueError("Las marcas de tiempo de la lectura deben ser UTC con zona horaria.")


@dataclass(frozen=True)
class TransicionConectividadAutomate:
    """Registro inmutable de cambio de estado de enlace de un autómata."""

    dispositivo_id: str
    estado: EstadoDispositivo
    t_utc: datetime
    origen: OrigenTransicionConectividad

    def __post_init__(self) -> None:
        if self.t_utc.tzinfo is None:
            raise ValueError("La marca de tiempo de la transición debe ser UTC con zona horaria.")
        if self.estado not in (EstadoDispositivo.ONLINE, EstadoDispositivo.OFFLINE):
            raise ValueError(f"Estado de conectividad inválido: {self.estado}")
