"""src/application/dtos/asistencia_dto.py — DTOs de la asistencia técnica (#321)."""

from pydantic import BaseModel, ConfigDict, Field

from src.application.dtos.tipos import FechaHoraUTC
from src.domain.asistencia.value_objects import MotivoAsistencia, NivelHallazgo


class DiagnosticarRequestDTO(BaseModel):
    planta_id: str = Field(min_length=1, max_length=64)
    motivo: MotivoAsistencia
    dispositivo_id: str | None = Field(
        default=None, min_length=1, max_length=64, description="Sin equipo, se revisan todos los de la planta"
    )


class HallazgoDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    codigo: str = Field(description="Identificador estable del hallazgo")
    nivel: NivelHallazgo
    texto: str
    dispositivo_id: str | None
    dispositivo_nombre: str | None
    medido_en: FechaHoraUTC | None


class DiagnosticoDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    hallazgos: list[HallazgoDTO]
    sugerencia: str
    evaluado_en: FechaHoraUTC
