# src/application/dtos/factura_dtos.py
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class FacturaParseadaDTO(BaseModel):
    """Datos energéticos y económicos extraídos de una factura PDF.

    DTO independiente del histórico de facturas: no requiere planta_id
    ni representa un registro persistido.
    """

    distribuidora: str
    periodo: str | None = None
    numero_factura: str | None = Field(
        default=None,
        validation_alias="numeroFactura",
        serialization_alias="numeroFactura",
    )
    tarifa: str | None = None

    potencia_contratada_punta_kw: float | None = Field(
        default=None,
        validation_alias="potenciaContratadaPuntaKw",
        serialization_alias="potenciaContratadaPuntaKw",
    )
    potencia_contratada_fuera_punta_kw: float | None = Field(
        default=None,
        validation_alias="potenciaContratadaFueraPuntaKw",
        serialization_alias="potenciaContratadaFueraPuntaKw",
    )
    potencia_registrada_punta_kw: float | None = Field(
        default=None,
        validation_alias="potenciaRegistradaPuntaKw",
        serialization_alias="potenciaRegistradaPuntaKw",
    )
    potencia_registrada_fuera_punta_kw: float | None = Field(
        default=None,
        validation_alias="potenciaRegistradaFueraPuntaKw",
        serialization_alias="potenciaRegistradaFueraPuntaKw",
    )

    energia_registrada_activa_kwh: float | None = Field(
        default=None,
        validation_alias="energiaRegistradaActivaKwh",
        serialization_alias="energiaRegistradaActivaKwh",
    )
    energia_registrada_reactiva_punta_kvarh: float | None = Field(
        default=None,
        validation_alias="energiaRegistradaReactivaPuntaKvarh",
        serialization_alias="energiaRegistradaReactivaPuntaKvarh",
    )
    energia_registrada_reactiva_resto_kvarh: float | None = Field(
        default=None,
        validation_alias="energiaRegistradaReactivaRestoKvarh",
        serialization_alias="energiaRegistradaReactivaRestoKvarh",
    )
    energia_registrada_reactiva_valle_kvarh: float | None = Field(
        default=None,
        validation_alias="energiaRegistradaReactivaValleKvarh",
        serialization_alias="energiaRegistradaReactivaValleKvarh",
    )

    numero_cliente: str | None = Field(
        default=None,
        validation_alias="numeroCliente",
        serialization_alias="numeroCliente",
    )
    numero_cuenta: str | None = Field(
        default=None,
        validation_alias="numeroCuenta",
        serialization_alias="numeroCuenta",
    )
    titular_suministro: str | None = Field(
        default=None,
        validation_alias="titularSuministro",
        serialization_alias="titularSuministro",
    )
    numero_suministro: str | None = Field(
        default=None,
        validation_alias="numeroSuministro",
        serialization_alias="numeroSuministro",
    )
    numero_cesp: str | None = Field(
        default=None,
        validation_alias="numeroCesp",
        serialization_alias="numeroCesp",
    )
    periodo_desde: str | None = Field(
        default=None,
        validation_alias="periodoDesde",
        serialization_alias="periodoDesde",
    )
    periodo_hasta: str | None = Field(
        default=None,
        validation_alias="periodoHasta",
        serialization_alias="periodoHasta",
    )
    dias_facturados: int | None = Field(
        default=None,
        validation_alias="diasFacturados",
        serialization_alias="diasFacturados",
    )

    potencia_contratada_kw: float | None = Field(
        default=None,
        validation_alias="potenciaContratadaKw",
        serialization_alias="potenciaContratadaKw",
    )
    potencia_maxima_registrada_kw: float | None = Field(
        default=None,
        validation_alias="potenciaMaximaRegistradaKw",
        serialization_alias="potenciaMaximaRegistradaKw",
    )

    energia_activa_kwh: float | None = Field(
        default=None,
        validation_alias="energiaActivaKwh",
        serialization_alias="energiaActivaKwh",
    )
    energia_reactiva_inductiva_kvarh: float | None = Field(
        default=None,
        validation_alias="energiaReactivaInductivaKvarh",
        serialization_alias="energiaReactivaInductivaKvarh",
    )
    energia_reactiva_capacitiva_kvarh: float | None = Field(
        default=None,
        validation_alias="energiaReactivaCapacitivaKvarh",
        serialization_alias="energiaReactivaCapacitivaKvarh",
    )

    cos_phi: float | None = Field(
        default=None,
        validation_alias="cosPhi",
        serialization_alias="cosPhi",
    )
    recargo_reactiva_ars: float | None = Field(
        default=None,
        validation_alias="recargoReactivaArs",
        serialization_alias="recargoReactivaArs",
    )
    recargo_exceso_potencia_ars: float | None = Field(
        default=None,
        validation_alias="recargoExcesoPotenciaArs",
        serialization_alias="recargoExcesoPotenciaArs",
    )
    importe_potencia_ars: float | None = Field(
        default=None,
        validation_alias="importePotenciaArs",
        serialization_alias="importePotenciaArs",
    )
    importe_neto_ars: float | None = Field(
        default=None,
        validation_alias="importeNetoArs",
        serialization_alias="importeNetoArs",
    )
    importe_impuestos_ars: float | None = Field(
        default=None,
        validation_alias="importeImpuestosArs",
        serialization_alias="importeImpuestosArs",
    )

    total_a_pagar_ars: float = Field(
        validation_alias="totalAPagarArs",
        serialization_alias="totalAPagarArs",
    )
    confianza_media_ocr: float | None = Field(
        default=None,
        ge=0,
        le=100,
        validation_alias="confianzaMediaOcr",
        serialization_alias="confianzaMediaOcr",
        description=(
            "Promedio (de 0 a 100) de la confianza que Tesseract informa para las palabras reconocidas. "
            "Es una estimación del motor OCR, no la probabilidad de que el texto ni los campos de la factura "
            "se hayan interpretado correctamente. Es null cuando no se dispone de confianza OCR."
        ),
    )
    metodo_extraccion: Literal["texto_nativo", "ocr"] | None = Field(
        default=None,
        validation_alias="metodoExtraccion",
        serialization_alias="metodoExtraccion",
    )

    model_config = ConfigDict(
        populate_by_name=True,
        serialize_by_alias=True,
    )


class DiagnosticoFacturaDTO(BaseModel):
    """Resultado del diagnóstico técnico y económico de una factura."""

    resumen_ejecutivo: str = Field(
        serialization_alias="resumenEjecutivo",
    )
    parametros_tecnicos: dict[str, float | str | None] = Field(
        default_factory=dict,
        serialization_alias="parametrosTecnicos",
    )
    recomendaciones: list[str] = Field(default_factory=list)
    cos_phi_actual: float | None = Field(
        default=None,
        serialization_alias="cosPhiActual",
    )
    cos_phi_objetivo: float = Field(
        default=0.98,
        serialization_alias="cosPhiObjetivo",
    )
    potencia_reactiva_compensacion_kvar: float | None = Field(
        default=None,
        serialization_alias="potenciaReactivaCompensacionKvar",
    )
    ahorro_mensual_estimado_ars: float | None = Field(
        default=None,
        serialization_alias="ahorroMensualEstimadoArs",
    )
