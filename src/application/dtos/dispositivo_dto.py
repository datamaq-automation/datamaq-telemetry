"""src/application/dtos/dispositivo_dto.py."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.application.dtos.tipos import FechaHoraUTC
from src.domain.telemetria.exceptions import TipoInstalacionInvalidoError
from src.domain.telemetria.servicios.calibracion_medidor import normalizar_tipo_instalacion


class DispositivoBaseDTO(BaseModel):
    device_uid: str
    nombre: str = "Nuevo Powermeter"
    modelo: str = "SmartPlus"
    planta_id: str | None = None
    area_id: str | None = None
    nodo_unifilar_id: str | None = None
    numero_serie: str | None = None
    version_hw: str | None = None
    version_fw: str | None = None
    ubicacion_tag: str | None = None
    esta_activo: bool = True
    tipo_instalacion: str = "CONSUMO"
    fases_con_ti: str = "R,S,T"
    ct_fases_invertidas: str = ""
    correccion_angular_fases: str = ""
    categoria_tarifaria: str | None = "T2"
    penalizacion_reactiva_aplica: bool = True
    invertido: bool = False
    orden_fases: list[str] | None = None
    ct_ratio: Decimal | float | None = None


class DispositivoCreateDTO(DispositivoBaseDTO):
    @field_validator("tipo_instalacion")
    @classmethod
    def validar_tipo_instalacion(cls, v: str) -> str:
        try:
            return normalizar_tipo_instalacion(v)
        except TipoInstalacionInvalidoError as error:
            raise ValueError(error.mensaje) from error


class DispositivoUpdateDTO(BaseModel):
    nombre: str | None = Field(None, min_length=1, max_length=120)
    ubicacion_tag: str | None = Field(None, max_length=150)
    numero_serie: str | None = Field(None, max_length=100)
    tipo_instalacion: str | None = Field(None, description="CONSUMO, GENERACION_FV o 1P2W")
    fases_con_ti: str | None = Field(None, description="R,S,T o S,T o R,T")
    ct_fases_invertidas: str | None = Field(None, description="R,S,T o R o S")
    correccion_angular_fases: str | None = Field(None, description="Ej: R:-60,S:60")
    invertido: bool | None = None
    orden_fases: list[str] | None = None
    ct_ratio: Decimal | float | None = None
    categoria_tarifaria: str | None = Field(
        None,
        description="Categoría tarifaria de la distribuidora (string libre), p. ej. T1-R, T2, T3-BT, T3-MT, T5M12",
    )
    penalizacion_reactiva_aplica: bool | None = None
    esta_activo: bool | None = None
    planta_id: str | None = None


DispositivoActualizarDTO = DispositivoUpdateDTO


class DispositivoResponseDTO(DispositivoBaseDTO):
    id: str
    estado: str
    visto_por_ultima_vez: FechaHoraUTC | None = None
    creado_en: FechaHoraUTC
    actualizado_en: FechaHoraUTC
    voltage_linea_V: float | None = None
    model_config = ConfigDict(from_attributes=True)


ORDENES_FASES_VALIDOS = {"R-S-T", "R-T-S", "S-R-T", "S-T-R", "T-R-S", "T-S-R"}


class CalibracionDispositivoRequestDTO(BaseModel):
    orden_fases: str | None = Field(None, description="Permutación fasorial (ej. 'R-S-T', 'R-T-S', 'S-R-T')")
    invertido: bool | None = Field(None, description="Inversión global de polaridad TI")
    polaridad_ti: dict[str, Any] | None = Field(None, description="Polaridad individual de TI por fase")
    offsets_angulares: dict[str, Any] | None = Field(None, description="Compensación angular continua por fase")
    ct_ratio: Decimal | float | None = Field(None, description="Relación de transformación de corriente (CT ratio)")
    motivo: str = Field(..., min_length=5, description="Justificación técnica obligatoria del cambio")

    @field_validator("orden_fases")
    @classmethod
    def validar_orden_fases(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v_clean = v.strip().upper().replace(",", "-").replace(" ", "")
        if v_clean not in ORDENES_FASES_VALIDOS:
            raise ValueError(f"Orden de fases no válido: '{v}'. Debe ser uno de {sorted(ORDENES_FASES_VALIDOS)}.")
        return v_clean

    @field_validator("motivo")
    @classmethod
    def validar_motivo(cls, v: str) -> str:
        if not v or len(v.strip()) < 5:
            raise ValueError("El motivo es obligatorio y debe tener al menos 5 caracteres.")
        return v.strip()


class CalibracionDispositivoResponseDTO(BaseModel):
    id: str
    device_uid: str
    orden_fases: str | None = None
    invertido: bool = False
    polaridad_ti: dict[str, Any] | None = None
    offsets_angulares: dict[str, Any] | None = None
    ct_ratio: Decimal | float | None = None
    updated_at: datetime
    mensaje: str = "Calibración actualizada exitosamente"

    model_config = ConfigDict(from_attributes=True)
