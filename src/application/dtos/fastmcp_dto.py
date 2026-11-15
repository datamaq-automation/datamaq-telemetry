# src/application/dtos/fastmcp_dto.py
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ReporteConsumoPeriodoResponseDTO(BaseModel):
    """DTO para el reporte consolidado de consumo energético y segregación por franjas horarias."""

    planta_id: str = Field(..., description="Identificador único de la planta industrial")
    periodo_desde: datetime = Field(..., description="Fecha y hora de inicio del período analizado (UTC)")
    periodo_hasta: datetime = Field(..., description="Fecha y hora de fin del período analizado (UTC)")
    energia_activa_total_kwh: float = Field(
        ..., description="Energía activa total consumida en el período en kWh (redondeada a 2 decimales)"
    )
    energia_reactiva_total_kvarh: float = Field(
        ..., description="Energía reactiva inductiva total consumida en kVArh (redondeada a 2 decimales)"
    )
    energia_punta_kwh: float | None = Field(
        None, description="Energía activa consumida en franja punta en kWh (None si franjas no configuradas)"
    )
    energia_resto_kwh: float | None = Field(
        None, description="Energía activa consumida en franja resto en kWh (None si franjas no configuradas)"
    )
    energia_valle_kwh: float | None = Field(
        None, description="Energía activa consumida en franja valle en kWh (None si franjas no configuradas)"
    )
    factor_potencia_medio: float | None = Field(
        None, description="Factor de potencia medio ponderado (cos φ) del período analizado"
    )
    estado_franjas: Literal["configuradas", "franjas_no_configuradas"] = Field(
        ..., description="Estado de configuración de franjas horarias según contrato de acometida"
    )
    distribuidora: str | None = Field(
        None, description="Distribuidora eléctrica concesionaria (ej. edesur, edenor, edelap)"
    )
    tarifa: str | None = Field(None, description="Categoría tarifaria aplicada en la acometida (ej. T3-MT, T5, etc.)")
    dispositivos_involucrados: list[str] = Field(
        default_factory=list, description="Lista de device_ids de los medidores frontera de la acometida"
    )
    descargo_tecnico: str = Field(
        ..., description="Aclaración técnica sobre el cálculo de franjas y cuadro tarifario aplicado"
    )
