"""src/application/dtos/topologia_dtos.py — DTOs de frontera para casos de uso de topología."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RegistrarOrganizacionDTO(BaseModel):
    """Payload de entrada para registrar una nueva organización."""

    id: str
    nombre: str
    cuit: str | None = None
    email_contacto: str | None = None
    telefono_contacto: str | None = None
    es_cooperativa: bool = False

    model_config = ConfigDict(from_attributes=True)


class OrganizacionOutputDTO(BaseModel):
    """Representación de salida de una organización."""

    id: str
    nombre: str
    cuit: str | None = None
    email_contacto: str | None = None
    telefono_contacto: str | None = None
    es_cooperativa: bool
    creado_en: datetime
    actualizado_en: datetime

    model_config = ConfigDict(from_attributes=True)


class RegistrarPlantaDTO(BaseModel):
    """Payload de entrada para registrar una nueva planta."""

    id: str
    organizacion_id: str
    nombre: str
    slug: str | None = None
    direccion: str | None = None
    latitud: float | None = None
    longitud: float | None = None
    layout_svg_url: str | None = None

    model_config = ConfigDict(from_attributes=True)


class PlantaOutputDTO(BaseModel):
    """Representación de salida resumida de una planta."""

    id: str
    organizacion_id: str
    nombre: str
    slug: str
    direccion: str | None = None
    latitud: float | None = None
    longitud: float | None = None
    layout_svg_url: str | None = None
    cantidad_zonas: int = 0
    cantidad_dispositivos: int = 0

    model_config = ConfigDict(from_attributes=True)


class ZonaPlantaDTO(BaseModel):
    """DTO representativo de una zona espacial dentro de una planta."""

    id: str
    nombre: str
    x: float
    y: float
    ancho: float
    alto: float

    model_config = ConfigDict(from_attributes=True)


class DispositivoLayoutDTO(BaseModel):
    """DTO representativo de la ubicación espacial de un medidor/dispositivo."""

    id: str
    device_id: str
    x: float
    y: float
    zona_id: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ModificarLayoutPlantaDTO(BaseModel):
    """Payload para actualizar las zonas y asignaciones de layout de una planta."""

    planta_id: str
    zonas: list[ZonaPlantaDTO] = Field(default_factory=list)
    dispositivos: list[DispositivoLayoutDTO] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class ConsultarEstructuraPlantaDTO(BaseModel):
    """Parámetro de consulta para obtener la estructura completa de una planta."""

    planta_id: str


class ActivoUnifilarOutputDTO(BaseModel):
    """Representación de un activo unifilar en el árbol eléctrico."""

    id: str
    planta_id: str
    nombre: str
    tipo: str
    tension_nominal: str
    parent_id: str | None = None
    device_id: str | None = None
    potencia_nominal_kw: float | None = None
    capacidad_nominal_kva: float | None = None
    categoria_uso: str | None = None
    uso_significativo: bool = False
    orden: int = 0

    model_config = ConfigDict(from_attributes=True)


class EstructuraPlantaOutputDTO(BaseModel):
    """Estructura agregada completa de la planta con sus zonas, layouts y diagrama unifilar."""

    planta: PlantaOutputDTO
    zonas: list[ZonaPlantaDTO]
    dispositivos: list[DispositivoLayoutDTO]
    activos_unifilar: list[ActivoUnifilarOutputDTO]

    model_config = ConfigDict(from_attributes=True)
