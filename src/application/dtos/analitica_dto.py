# src/application/dtos/analitica_dto.py
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class AnaliticaBancoCapacitoresPlantaDTO(BaseModel):
    planta_id: str = Field(..., description="Identificador único de la planta")
    periodo_dias: int = Field(default=30, description="Ventana de análisis en días (ISO 50001: mínimo 30)")
    periodo_dias_analizado: int = Field(
        default=30, description="Días analizados en la ventana histórica (ISO 50001: mínimo 30)"
    )
    potencia_activa_promedio_kw: float | None = Field(..., description="Potencia activa promedio P (kW)")
    potencia_reactiva_promedio_kvar: float | None = Field(
        default=None, description="Potencia reactiva promedio Q (kVAr)"
    )
    potencia_reactiva_max_kvar: float | None = Field(
        default=None, description="Potencia reactiva máxima Q_max (kVAr) en el período"
    )
    fp_promedio: float | None = Field(default=None, description="Factor de potencia promedio registrado")
    fp_objetivo: float = Field(default=0.95, description="Factor de potencia objetivo ENRE 628/2024 (0.95)")
    qc_necesaria_kvar: float | None = Field(
        default=None, description="Potencia reactiva de compensación necesaria Qc (kVAr)"
    )
    banco_comercial_sugerido_kvar: float | None = Field(
        default=None, description="Capacidad del banco de capacitores comercial sugerido (kVAr)"
    )
    escalones_sugeridos_kvar: list[float] = Field(
        default_factory=list, description="Desglose modular de escalones sugeridos"
    )
    sobrecompensacion_sostenida: bool = Field(
        default=False, description="True si Q_max <= 0 (planta en régimen capacitivo durante todo el período)"
    )
    razon_no_recomendacion: str | None = Field(
        default=None,
        description="Razón por la que no se recomienda banco (ej. 'FP superior a 0.95', 'Período insuficiente')",
    )
    pendiente_30_dias: bool = Field(
        default=False, description="True si período < 30 días (en evaluación, falta histórico)"
    )
    fecha_calculo: datetime = Field(..., description="Fecha y hora ISO del cálculo")


class AnaliticaPenalizacionesPlantaDTO(BaseModel):
    planta_id: str = Field(..., description="Identificador único de la planta")
    periodo_dias: int = Field(default=7, description="Ventana de análisis en días")
    disponible: bool = Field(
        default=False, description="True si hubo histórico con FP y se calcularon intervalos y horas bajo FP"
    )
    motivo_no_disponible: str | None = Field(
        default=None, description="Por qué falta la penalización en ARS (o por qué no hay histórico)"
    )
    intervalos_bajo_fp_count: int | None = Field(
        default=None, description="Cantidad de intervalos de medición con FP < 0.95; None si no disponible"
    )
    horas_bajo_fp: float | None = Field(
        default=None, description="Horas acumuladas con bajo factor de potencia; None si no disponible"
    )
    penalizacion_estimada_ars: float | None = Field(
        default=None, description="Penalización estimada acumulada en ARS; None si no disponible"
    )
    moneda: str = Field(default="ARS", description="Código de moneda")
    timestamp_calculo: datetime = Field(..., description="Fecha y hora ISO del cálculo")
    periodo_facturacion: str | None = Field(
        default=None, description="Período de facturación AAAA-MM si la cifra es por período; None si es por ventana"
    )
    distribuidora: str | None = Field(default=None, description="Distribuidora de la factura del período")
    tarifa: str | None = Field(default=None, description="Tarifa de la distribuidora aplicada en el período")
    fuente_archivo: str | None = Field(default=None, description="Factura real que respalda la cifra")
    concepto: str | None = Field(default=None, description="Qué mide la cifra (recargo o penalización reactiva)")

    @field_validator("penalizacion_estimada_ars", mode="after")
    @classmethod
    def _redondear_penalizacion_ars(cls, v: float | None) -> float | None:
        if v is not None:
            return round(v, 2)
        return v


class OptimizacionCSCResponseDTO(BaseModel):
    """Respuesta del recomendador determinista de Capacidad de Suministro Convenida (CSC)."""

    planta_id: str = Field(
        ...,
        description="Identificador único de la planta",
        validation_alias="plantaId",
        serialization_alias="plantaId",
    )
    distribuidora: str = Field(..., description="Distribuidora eléctrica concesionaria")
    esquema_potencia: str = Field(
        ...,
        description="Esquema contractual (capacidad_unica o por_franja)",
        validation_alias="esquemaPotencia",
        serialization_alias="esquemaPotencia",
    )
    csc_actual_kw: float = Field(
        ...,
        description="Capacidad contratada actual (kW)",
        validation_alias="cscActualKw",
        serialization_alias="cscActualKw",
    )
    csc_recomendada_kw: float = Field(
        ...,
        description="Capacidad de Suministro Convenida óptima recomendada (kW)",
        validation_alias="cscRecomendadaKw",
        serialization_alias="cscRecomendadaKw",
    )
    csc_recomendada_punta_kw: float | None = Field(
        default=None,
        description="Capacidad óptima en horas punta (kW) si aplica franja",
        validation_alias="cscRecomendadaPuntaKw",
        serialization_alias="cscRecomendadaPuntaKw",
    )
    csc_recomendada_fuera_punta_kw: float | None = Field(
        default=None,
        description="Capacidad óptima fuera de punta (kW) si aplica franja",
        validation_alias="cscRecomendadaFueraPuntaKw",
        serialization_alias="cscRecomendadaFueraPuntaKw",
    )
    ahorro_anual_estimado_ars: float = Field(
        ...,
        description="Ahorro anual proyectado en moneda local (ARS)",
        validation_alias="ahorroAnualEstimadoArs",
        serialization_alias="ahorroAnualEstimadoArs",
    )
    costo_actual_anual_ars: float = Field(
        ...,
        description="Costo anual proyectado con la capacidad actual (ARS)",
        validation_alias="costoActualAnualArs",
        serialization_alias="costoActualAnualArs",
    )
    costo_optimizado_anual_ars: float = Field(
        ...,
        description="Costo anual proyectado con la capacidad recomendada (ARS)",
        validation_alias="costoOptimizadoAnualArs",
        serialization_alias="costoOptimizadoAnualArs",
    )
    meses_analizados: int = Field(
        ...,
        description="Cantidad de meses históricos evaluados",
        validation_alias="mesesAnalizados",
        serialization_alias="mesesAnalizados",
    )
    cuantil_utilizado: float = Field(
        default=0.3333,
        description="Cuantil ponderado determinista utilizado (1 - 1/k = 1/3)",
        validation_alias="cuantilUtilizado",
        serialization_alias="cuantilUtilizado",
    )
    descargo_legal: str = Field(
        ...,
        description="Aviso legal informativo",
        validation_alias="descargoLegal",
        serialization_alias="descargoLegal",
    )

    @field_validator("ahorro_anual_estimado_ars", "costo_actual_anual_ars", "costo_optimizado_anual_ars", mode="after")
    @classmethod
    def _redondear_costos_ars(cls, v: float) -> float:
        return round(v, 2)

    model_config = {
        "populate_by_name": True,
        "serialize_by_alias": True,
    }
