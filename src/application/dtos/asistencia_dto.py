"""src/application/dtos/asistencia_dto.py — DTOs de la asistencia técnica (#321)."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from src.application.dtos.tipos import FechaHoraUTC
from src.domain.asistencia.entities import CasoAsistencia
from src.domain.asistencia.value_objects import EstadoCaso, MotivoAsistencia, NivelHallazgo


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


class CrearCasoRequestDTO(DiagnosticarRequestDTO):
    """El diagnóstico lo calcula el servidor: si el pedido trae uno, se ignora."""

    descripcion: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    clave_envio: UUID = Field(description="La genera la app por formulario: repetirla devuelve el mismo caso")


class CambiarEstadoCasoRequestDTO(BaseModel):
    estado: EstadoCaso


class FiltroCasosDTO(BaseModel):
    estado: EstadoCaso | None = None
    planta_id: str | None = Field(default=None, min_length=1, max_length=64)
    limite: int = Field(default=50, ge=1, le=200)


class CasoResumenDTO(BaseModel):
    id: str
    planta_id: str
    planta_nombre: str
    dispositivo_id: str | None
    dispositivo_nombre: str | None
    motivo: MotivoAsistencia
    estado: EstadoCaso
    creado_en: FechaHoraUTC
    actualizado_en: FechaHoraUTC
    creado_por_mi: bool

    @classmethod
    def desde_caso(cls, caso: CasoAsistencia, planta_nombre: str, usuario_id: str) -> "CasoResumenDTO":
        return cls(
            id=caso.id,
            planta_id=caso.pedido.planta_id,
            planta_nombre=planta_nombre,
            dispositivo_id=caso.pedido.dispositivo_id,
            dispositivo_nombre=caso.dispositivo_nombre,
            motivo=caso.pedido.motivo,
            estado=caso.estado,
            creado_en=caso.creado_en,
            actualizado_en=caso.actualizado_en,
            creado_por_mi=caso.pedido.usuario_id == usuario_id,
        )


class CasoDTO(CasoResumenDTO):
    descripcion: str
    diagnostico: DiagnosticoDTO
    creado_por: str | None = Field(description="Correo de quien lo abrió. Solo lo recibe `superadmin`")
