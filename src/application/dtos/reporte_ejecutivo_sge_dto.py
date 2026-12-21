"""src/application/dtos/reporte_ejecutivo_sge_dto.py — DTOs para Reporte Ejecutivo ISO 50001 (#344)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.application.dtos.plan_accion_dto import PlanAccionResponseDTO
from src.application.dtos.sge_dto import AhorrosCusumResponseDTO, LineaBaseResponseDTO


class ResumenPlanesAccionDTO(BaseModel):
    total: int
    propuestos: int
    en_ejecucion: int = Field(alias="enEjecucion")
    verificados: int
    meta_ahorro_total_kwh: float = Field(alias="metaAhorroTotalKwh")
    ahorro_verificado_total_kwh: float = Field(alias="ahorroVerificadoTotalKwh")
    planes: list[PlanAccionResponseDTO] = Field(default_factory=list)

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class ReporteEjecutivoIso50001DTO(BaseModel):
    planta_id: str = Field(alias="plantaId")
    planta_nombre: str = Field(alias="plantaNombre")
    generado_en: str = Field(alias="generadoEn")
    norma: str = "ISO 50001:2018 / ISO 50006:2014"
    lineas_base: list[LineaBaseResponseDTO] = Field(default_factory=list, alias="lineasBase")
    ahorros_cusum: AhorrosCusumResponseDTO | None = Field(default=None, alias="ahorrosCusum")
    planes_accion: ResumenPlanesAccionDTO = Field(alias="planesAccion")
    enpi_tipo: Literal["energia_por_unidad", "solo_energia", "sin_datos"] | None = Field(default=None, alias="enpiTipo")
    enpi_valor: float | None = Field(default=None, alias="enpiValor")
    enpi_unidad: str | None = Field(default=None, alias="enpiUnidad")
    huecos: list[str] = Field(default_factory=list)
    distribuidora: str | None = None
    tarifa: str | None = None
    detalle_tarifa: str | None = Field(default=None, alias="detalleTarifa")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)
