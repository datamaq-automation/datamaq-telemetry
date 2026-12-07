"""src/domain/sgc/value_objects.py — Value Objects SGC ISO 9001:2015 (#333)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from src.domain.sgc.exceptions import PuestaEnServicioInvalidaError


class EstadoPuestaEnServicio(str, Enum):
    """Máquina de estados finita de una puesta en servicio industrial."""

    PLANIFICADA = "PLANIFICADA"
    RELEVAMIENTO_IN_SITU = "RELEVAMIENTO_IN_SITU"
    CONEXIONADO_FISICO = "CONEXIONADO_FISICO"
    VALIDACION_METROLOGICA = "VALIDACION_METROLOGICA"
    HOMOLOGADA = "HOMOLOGADA"
    RECHAZADA_NO_CONFORME = "RECHAZADA_NO_CONFORME"


class SeveridadNoConformidad(str, Enum):
    """Severidad de una salida no conforme según ISO 9001 §8.7."""

    CRITICA = "CRITICA"
    MAYOR = "MAYOR"
    MENOR = "MENOR"


@dataclass(frozen=True)
class NoConformidadMetrologica:
    """Registro inmutable de una no conformidad detectada durante la puesta en marcha."""

    codigo: str
    descripcion: str
    sugerencia_correctiva: str
    severidad: SeveridadNoConformidad = SeveridadNoConformidad.MAYOR
    fase_afectada: str | None = None
    resuelta: bool = False
    observacion_resolucion: str | None = None

    def __post_init__(self) -> None:
        if not self.codigo.strip():
            raise PuestaEnServicioInvalidaError("El código de la no conformidad no puede estar vacío.")
        if not self.descripcion.strip():
            raise PuestaEnServicioInvalidaError("La descripción de la no conformidad no puede estar vacía.")
        if not self.sugerencia_correctiva.strip():
            raise PuestaEnServicioInvalidaError("La sugerencia correctiva no puede estar vacía.")


@dataclass(frozen=True)
class OrdenTrabajoSgc:
    """Identificación inmutable de la orden de trabajo de puesta en servicio."""

    orden_trabajo_id: str
    planta_id: str
    dispositivo_id: str
    responsable: str
    fecha_programada: datetime

    def __post_init__(self) -> None:
        for campo, valor in (
            ("orden_trabajo_id", self.orden_trabajo_id),
            ("planta_id", self.planta_id),
            ("dispositivo_id", self.dispositivo_id),
            ("responsable", self.responsable),
        ):
            if not valor.strip():
                raise PuestaEnServicioInvalidaError(f"El campo '{campo}' de la orden de trabajo es obligatorio.")
