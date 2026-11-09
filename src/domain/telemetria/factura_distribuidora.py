"""src/domain/telemetria/factura_distribuidora.py — Entidad de Factura de Distribuidora con balance contable."""

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from src.domain.telemetria.exceptions import FacturaDesbalanceadaError

MetodoIngesta = Literal["pdf_nativo", "ocr_asistido", "manual"]


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class FacturaDistribuidora:
    """Factura emitida por una distribuidora eléctrica con validación de balance contable."""

    distribuidora: str
    organizacion_id: str
    planta_id: str
    acometida_id: str
    periodo_facturacion: str
    csc_kw: Decimal
    adquirida_kw: Decimal
    cargos_potencia_ars: Decimal
    cargos_energia_ars: Decimal
    recargo_exceso_ars: Decimal
    otros_cargos_impuestos_ars: Decimal
    total_facturado_ars: Decimal
    metodo_ingesta: str
    id: int | None = None
    numero_liquidacion: str | None = None
    fecha_emision: date | None = None
    fecha_vencimiento: date | None = None
    consumo_kwh_punta: Decimal = Decimal("0.00")
    consumo_kwh_valle: Decimal = Decimal("0.00")
    consumo_kwh_resto: Decimal = Decimal("0.00")
    penalizacion_reactiva_ars: Decimal = Decimal("0.00")
    archivo_adjunto_hash: str | None = None
    creado_en: datetime = field(default_factory=ahora_utc)

    def __post_init__(self) -> None:
        suma_cargos = (
            Decimal(str(self.cargos_potencia_ars))
            + Decimal(str(self.cargos_energia_ars))
            + Decimal(str(self.recargo_exceso_ars))
            + Decimal(str(self.penalizacion_reactiva_ars))
            + Decimal(str(self.otros_cargos_impuestos_ars))
        )
        total = Decimal(str(self.total_facturado_ars))
        diferencia = abs(total - suma_cargos)
        if diferencia > Decimal("1.00"):
            raise FacturaDesbalanceadaError(
                f"Ecuación contable desbalanceada: total_facturado_ars ({total}) != "
                f"suma_cargos ({suma_cargos}). Diferencia: {diferencia:.2f} ARS (tolerancia máxima: $1.00 ARS).",
                diferencia=diferencia,
            )
