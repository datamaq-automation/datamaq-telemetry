# src/application/dtos/presupuesto_dtos.py
"""DTOs para el motor de presupuesto y cotización comercial (D23)."""

from pydantic import BaseModel, ConfigDict, Field


class SubitemPresupuestoDTO(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    codigo: str
    nombre: str
    descripcion: str = ""
    tarifa_ars: float = Field(ge=0.0)
    seleccionado: bool = True


class ItemDescuentoDTO(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    concepto: str
    porcentaje: float = Field(ge=0.0, le=100.0)
    monto_ars: float = Field(ge=0.0)


class PresupuestoObraRequestDTO(BaseModel):
    """Solicitud de cálculo de presupuesto de obra WBS."""

    model_config = ConfigDict(populate_by_name=True)

    codigos_subitems: list[str] | None = Field(
        default=None,
        description="Códigos de sub-ítems WBS a incluir (ej: ['b', 'e']). Si es None, aplica por defecto ['b', 'e'].",
    )
    cp: str | None = Field(
        default=None,
        description="Código Postal para resolución de viáticos y logística zonal.",
    )
    aplico_diagnostico_previo: bool = Field(
        default=False,
        description="Indica si se bonifica el monto de diagnóstico previo deducible.",
    )
    telefono_cliente: str | None = Field(
        default=None,
        description="Teléfono del cliente para el enlace de WhatsApp preformateado.",
    )


class PresupuestoCalculadoResponseDTO(BaseModel):
    """Respuesta con el desglose y montos totales del presupuesto calculado."""

    model_config = ConfigDict(populate_by_name=True)

    zona_nombre: str
    cp_destino: str | None = None
    subitems: list[SubitemPresupuestoDTO] = Field(default_factory=list)
    subtotal_mano_obra_ars: float = Field(ge=0.0)
    viaticos_ars: float = Field(ge=0.0)
    subtotal_bruto_ars: float = Field(ge=0.0)
    descuentos_aplicados: list[ItemDescuentoDTO] = Field(default_factory=list)
    total_descuentos_ars: float = Field(ge=0.0)
    diagnostico_previo_bonificado_ars: float = Field(ge=0.0, default=0.0)
    total_neto_ars: float = Field(ge=0.0)
    ahorro_total_ars: float = Field(ge=0.0)
    resumen_whatsapp: str
    resumen_texto_formal: str
    enlace_whatsapp: str = ""
