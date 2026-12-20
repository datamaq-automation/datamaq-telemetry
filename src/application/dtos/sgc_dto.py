"""src/application/dtos/sgc_dto.py — DTOs Pydantic v2 para el flujo SGC ISO 9001:2015 (#337)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CrearPuestaEnServicioRequestDTO(BaseModel):
    orden_trabajo_id: str = Field(min_length=1, max_length=64)
    dispositivo_id: str = Field(min_length=1, max_length=64)
    responsable: str = Field(min_length=1, max_length=150)
    fecha_programada: datetime


class AvanzarEstadoSgcRequestDTO(BaseModel):
    estado_destino: Literal[
        "PLANIFICADA",
        "RELEVAMIENTO_IN_SITU",
        "CONEXIONADO_FISICO",
        "VALIDACION_METROLOGICA",
        "HOMOLOGADA",
        "RECHAZADA_NO_CONFORME",
    ]
    motivo: str | None = None


class RegistrarCalibracionTIRequestDTO(BaseModel):
    ct_ratio: float = Field(gt=0)
    operador_responsable: str = Field(min_length=1, max_length=150)
    ct_fases_invertidas: list[str] = Field(default_factory=list)
    offsets_angulares_grados: dict[str, float] = Field(default_factory=dict)
    orden_fases: str = Field(default="RST", min_length=3, max_length=3)
    numeros_serie_sensores: dict[str, str] = Field(default_factory=dict)
    fotos_placa_refs: list[str] = Field(default_factory=list)
    motivo: str = Field(default="Calibración TI en puesta en servicio", min_length=1)
    orden_cambio_id: str | None = None


class MedicionFaseSgcDTO(BaseModel):
    tension_v: float = Field(default=220.0, gt=0)
    corriente_a: float = Field(default=10.0)
    potencia_activa_w: float = Field(default=2100.0)
    potencia_reactiva_var: float = Field(default=400.0)
    factor_potencia: float = Field(default=0.96, ge=-1.0, le=1.0)
    thd_i_pct: float = Field(default=3.0, ge=0.0)


class ValidarLecturaSgcRequestDTO(BaseModel):
    tiene_generacion_solar: bool = False
    carga_resistiva: bool = False
    fases_con_ti: list[str] | None = None
    fase_r: MedicionFaseSgcDTO = Field(default_factory=MedicionFaseSgcDTO)
    fase_s: MedicionFaseSgcDTO = Field(default_factory=MedicionFaseSgcDTO)
    fase_t: MedicionFaseSgcDTO = Field(default_factory=MedicionFaseSgcDTO)


class NoConformidadSgcDTO(BaseModel):
    codigo: str
    descripcion: str
    sugerencia_correctiva: str
    severidad: str
    fase_afectada: str | None = None
    resuelta: bool = False
    observacion_resolucion: str | None = None


class ResolverNoConformidadSgcRequestDTO(BaseModel):
    codigo: str = Field(min_length=1, max_length=64)
    observacion: str = Field(min_length=1, max_length=500)


class CrearOrdenCambioSgcRequestDTO(BaseModel):
    dispositivo_id: str = Field(min_length=1, max_length=64)
    motivo: str = Field(min_length=1, max_length=500)


class OrdenCambioSgcResponseDTO(BaseModel):
    id: str
    planta_id: str
    dispositivo_id: str
    motivo: str
    autorizado_por: str
    creada_en: datetime


class PuestaEnServicioResponseDTO(BaseModel):
    puesta_id: str
    orden_trabajo_id: str
    planta_id: str
    dispositivo_id: str
    responsable: str
    estado: str
    no_conformidades: list[NoConformidadSgcDTO]
    calibracion_ti: dict[str, object] | None = None
    calibraciones_anteriores: list[dict[str, object]] = Field(default_factory=list)
    checklist_completo: bool
    sha256_acta: str | None = None
