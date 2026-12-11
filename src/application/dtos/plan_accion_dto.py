"""src/application/dtos/plan_accion_dto.py — DTOs para Planes de Acción Energéticos (ISO 50001 §6.2)."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EstadoPlanAccionDTO = Literal["PROPUESTO", "EN_EJECUCION", "VERIFICADO"]


class HitoPlanAccionRequestDTO(BaseModel):
    titulo: str = Field(..., min_length=1, max_length=200)
    fecha_objetivo: date | None = Field(default=None, alias="fechaObjetivo")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class HitoPlanAccionResponseDTO(BaseModel):
    id: str
    titulo: str
    completado: bool
    fecha_objetivo: str | None = Field(default=None, alias="fechaObjetivo")
    completado_en: str | None = Field(default=None, alias="completadoEn")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class CrearPlanAccionRequestDTO(BaseModel):
    titulo: str = Field(..., min_length=1, max_length=200)
    descripcion: str = Field(default="", max_length=2000)
    meta_ahorro_kwh: float = Field(..., gt=0.0, alias="metaAhorroKwh")
    responsable: str = Field(..., min_length=1, max_length=150)
    fecha_inicio: date | None = Field(default=None, alias="fechaInicio")
    fecha_objetivo: date | None = Field(default=None, alias="fechaObjetivo")
    hitos: list[HitoPlanAccionRequestDTO] = Field(default_factory=list)

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class ActualizarEstadoPlanAccionRequestDTO(BaseModel):
    estado: EstadoPlanAccionDTO
    ahorro_verificado_kwh: float | None = Field(default=None, ge=0.0, alias="ahorroVerificadoKwh")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class ActualizarHitoPlanRequestDTO(BaseModel):
    completado: bool


class PlanAccionResponseDTO(BaseModel):
    id: str
    planta_id: str = Field(alias="plantaId")
    organizacion_id: str = Field(alias="organizacionId")
    titulo: str
    descripcion: str
    meta_ahorro_kwh: float = Field(alias="metaAhorroKwh")
    responsable: str
    fecha_inicio: str | None = Field(default=None, alias="fechaInicio")
    fecha_objetivo: str | None = Field(default=None, alias="fechaObjetivo")
    estado: EstadoPlanAccionDTO
    hitos: list[HitoPlanAccionResponseDTO] = Field(default_factory=list)
    ahorro_verificado_kwh: float | None = Field(default=None, alias="ahorroVerificadoKwh")
    creado_en: str = Field(alias="creadoEn")
    actualizado_en: str = Field(alias="actualizadoEn")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)
