"""src/domain/sge/plan_accion.py — Agregado PlanAccionEnergetico y ciclo PDCA (ISO 50001 §6.2 / #343)."""

from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Literal

from src.domain.sge.exceptions import (
    HitoPlanAccionNoEncontradoError,
    PlanAccionInvalidoError,
    TransicionPdcaInvalidaError,
)

EstadoPlanAccion = Literal["PROPUESTO", "EN_EJECUCION", "VERIFICADO"]
ESTADOS_PLAN_VALIDOS: frozenset[str] = frozenset({"PROPUESTO", "EN_EJECUCION", "VERIFICADO"})

TRANSICIONES_PDCA_VALIDAS: dict[str, frozenset[str]] = {
    "PROPUESTO": frozenset({"EN_EJECUCION"}),
    "EN_EJECUCION": frozenset({"VERIFICADO", "PROPUESTO"}),
    "VERIFICADO": frozenset(),
}


@dataclass(frozen=True)
class HitoPlanAccion:
    """Hito verificable dentro de un plan de acción energético."""

    id: str
    titulo: str
    completado: bool = False
    fecha_objetivo: date | None = None
    completado_en: datetime | None = None

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise PlanAccionInvalidoError("El identificador del hito no puede estar vacío.")
        if not self.titulo.strip():
            raise PlanAccionInvalidoError("El título del hito no puede estar vacío.")


@dataclass(frozen=True)
class PlanAccionEnergetico:
    """Agregado del Plan de Acción Energético y su ciclo PDCA (ISO 50001 §6.2)."""

    id: str
    planta_id: str
    organizacion_id: str
    titulo: str
    descripcion: str
    meta_ahorro_kwh: float
    responsable: str
    creado_en: datetime
    actualizado_en: datetime
    fecha_inicio: date | None = None
    fecha_objetivo: date | None = None
    estado: EstadoPlanAccion = "PROPUESTO"
    hitos: tuple[HitoPlanAccion, ...] = ()
    ahorro_verificado_kwh: float | None = None

    def __post_init__(self) -> None:
        if not self.titulo.strip():
            raise PlanAccionInvalidoError("El título del plan de acción no puede estar vacío.")
        if not self.responsable.strip():
            raise PlanAccionInvalidoError("El responsable del plan de acción no puede estar vacío.")
        if self.meta_ahorro_kwh <= 0:
            raise PlanAccionInvalidoError("La meta de ahorro en kWh debe ser mayor a cero.")
        if self.estado not in ESTADOS_PLAN_VALIDOS:
            raise PlanAccionInvalidoError(f"Estado PDCA inválido: {self.estado!r}.")
        if self.ahorro_verificado_kwh is not None and self.ahorro_verificado_kwh < 0:
            raise PlanAccionInvalidoError("El ahorro verificado en kWh no puede ser negativo.")
        if self.fecha_inicio and self.fecha_objetivo and self.fecha_objetivo < self.fecha_inicio:
            raise PlanAccionInvalidoError("La fecha objetivo no puede ser anterior a la fecha de inicio.")

    def transicionar_a(
        self,
        nuevo_estado: EstadoPlanAccion,
        ahora: datetime,
        ahorro_verificado_kwh: float | None = None,
    ) -> "PlanAccionEnergetico":
        """Ejecuta una transición válida del ciclo PDCA (PROPUESTO -> EN_EJECUCION -> VERIFICADO)."""
        if nuevo_estado not in ESTADOS_PLAN_VALIDOS:
            raise PlanAccionInvalidoError(f"Estado PDCA inválido: {nuevo_estado!r}.")
        permitidos = TRANSICIONES_PDCA_VALIDAS.get(self.estado, frozenset())
        if nuevo_estado not in permitidos:
            raise TransicionPdcaInvalidaError(
                f"Transición PDCA no permitida desde '{self.estado}' hacia '{nuevo_estado}'."
            )
        ahorro = self.ahorro_verificado_kwh if ahorro_verificado_kwh is None else ahorro_verificado_kwh
        return replace(
            self,
            estado=nuevo_estado,
            ahorro_verificado_kwh=ahorro,
            actualizado_en=ahora,
        )

    def actualizar_hito(
        self,
        hito_id: str,
        completado: bool,
        ahora: datetime,
    ) -> "PlanAccionEnergetico":
        """Actualiza el estado de completitud de un hito del plan."""
        encontrado = False
        nuevos: list[HitoPlanAccion] = []
        for h in self.hitos:
            if h.id == hito_id:
                encontrado = True
                nuevos.append(replace(h, completado=completado, completado_en=ahora if completado else None))
            else:
                nuevos.append(h)
        if not encontrado:
            raise HitoPlanAccionNoEncontradoError(f"No existe el hito '{hito_id}' en el plan '{self.id}'.")
        return replace(self, hitos=tuple(nuevos), actualizado_en=ahora)

    def agregar_hito(self, hito: HitoPlanAccion, ahora: datetime) -> "PlanAccionEnergetico":
        """Agrega un nuevo hito verificable al plan."""
        if any(h.id == hito.id for h in self.hitos):
            raise PlanAccionInvalidoError(f"Ya existe un hito con id '{hito.id}'.")
        return replace(self, hitos=(*self.hitos, hito), actualizado_en=ahora)
