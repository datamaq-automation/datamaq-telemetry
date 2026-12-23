"""src/application/dtos/sgc_registros_dto.py — DTOs de los registros FR-15 y FR-17 del SGC (#260)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from src.domain.sgc.plantillas_registros import Exigencia, TipoCampo, TipoRegistroSgc
from src.domain.sgc.registros import EstadoRegistroSgc


class _RequestRegistroSgc(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CrearRegistroSgcRequestDTO(_RequestRegistroSgc):
    tipo: TipoRegistroSgc
    planta_id: str = Field(min_length=1, max_length=64)
    dispositivo_id: str = Field(min_length=1, max_length=64)
    datos: dict[str, Any] = Field(default_factory=dict, description="Campos de la plantilla. Puede estar incompleto.")


class EditarRegistroSgcRequestDTO(_RequestRegistroSgc):
    datos: dict[str, Any] = Field(min_length=1, description="Solo los campos que cambian; null borra el campo.")


class NoLiberarRegistroSgcRequestDTO(_RequestRegistroSgc):
    motivo: str = Field(min_length=1, max_length=500)


class ReemplazarRegistroSgcRequestDTO(_RequestRegistroSgc):
    motivo: str = Field(min_length=1, max_length=500)


class FiltroRegistrosSgcDTO(BaseModel):
    tipo: TipoRegistroSgc | None = None
    estado: EstadoRegistroSgc | None = None
    planta_id: str | None = None
    dispositivo_id: str | None = None
    limite: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class ActorSgcDTO(BaseModel):
    usuario_id: str | None
    nombre: str
    ip: str | None = None


class RegistroSgcResponseDTO(BaseModel):
    id: str
    tipo: TipoRegistroSgc
    plantilla_version: str
    planta_id: str
    dispositivo_id: str
    estado: EstadoRegistroSgc
    datos: dict[str, Any]
    creado_por: str
    creado_en: datetime
    actualizado_en: datetime
    cerrado_por: str | None = Field(description="Quién liberó o no liberó.")
    cerrado_en: datetime | None
    motivo_no_liberado: str | None
    reemplaza_a_id: str | None
    motivo_reemplazo: str | None
    reemplazado_por_id: str | None
    recepcion_pendiente: bool = Field(description="Sin recepción firmada ni respuesta al correo.")
    sha256: str | None
    integridad_verificada: bool | None = Field(description="La huella coincide con el contenido; null en un borrador.")


class CampoPlantillaSgcDTO(BaseModel):
    clave: str
    seccion: str
    etiqueta: str
    tipo: TipoCampo
    exigencia: Exigencia
    opciones: list[str]


class PlantillaSgcResponseDTO(BaseModel):
    tipo: TipoRegistroSgc
    version: str
    titulo: str
    campos: list[CampoPlantillaSgcDTO]
