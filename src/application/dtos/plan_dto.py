"""src/application/dtos/plan_dto.py."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from src.application.dtos.tipos import FechaHoraUTC
from src.domain.telemetria.value_objects import VisibilidadPlan


class _PlanBaseDTO(BaseModel):
    nombre: str
    descripcion: str
    visibilidad: VisibilidadPlan
    retencion_dias: int
    granularidad_minutos: int
    max_dispositivos: int
    canales_notificacion: list[str]


class PlanCreateDTO(_PlanBaseDTO):
    precio_mensual_ars: Decimal


class PlanResponseDTO(_PlanBaseDTO):
    id: str
    # None: el rol del usuario no incluye la lectura de importes (Issue #318).
    precio_mensual_ars: Decimal | None
    creado_en: FechaHoraUTC
    actualizado_en: FechaHoraUTC
    model_config = ConfigDict(from_attributes=True)
