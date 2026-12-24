"""src/domain/sge/linea_base.py — Línea de base energética (EnB) congelada (ISO 50001 §6.5 / ISO 50006)."""

from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Literal

from src.domain.sge.exceptions import LineaBaseEnergeticaInvalidaError

TipoFuenteLineaBase = Literal["telemetria", "medicion_documentada"]
TIPOS_FUENTE_LINEA_BASE: frozenset[str] = frozenset({"telemetria", "medicion_documentada"})
TOLERANCIA_PERDIDAS_DEFECTO = 0.04


@dataclass(frozen=True)
class LineaBaseEnergetica:
    """Referencia histórica de un nodo. No se edita: para corregirla se registra otra que la reemplaza.

    Exige fuente y período (regla I5, decisión 2026-10-10): sin datos reales, el nodo no tiene línea de base.
    """

    id: str
    planta_id: str
    nodo_id: str
    nombre: str
    sec_referencia_kwh_unidad: float
    potencia_base_kw: float
    periodo_referencia_desde: date
    periodo_referencia_hasta: date
    congelada_en: date
    autorizado_por: str
    tipo_fuente: TipoFuenteLineaBase
    fuente: str
    unidades_producidas: float | None = None
    tolerancia_perdidas_pct: float = TOLERANCIA_PERDIDAS_DEFECTO
    reemplaza_a_id: str | None = None
    vigente: bool = True

    def __post_init__(self) -> None:
        for campo in ("id", "planta_id", "nodo_id", "nombre", "autorizado_por", "fuente"):
            if not str(getattr(self, campo) or "").strip():
                raise LineaBaseEnergeticaInvalidaError(f"La línea de base necesita '{campo}'.")
        if self.tipo_fuente not in TIPOS_FUENTE_LINEA_BASE:
            raise LineaBaseEnergeticaInvalidaError(f"Tipo de fuente desconocido: '{self.tipo_fuente}'.")
        for campo in ("sec_referencia_kwh_unidad", "potencia_base_kw", "tolerancia_perdidas_pct"):
            valor = getattr(self, campo)
            if not isfinite(valor) or valor < 0.0:
                raise LineaBaseEnergeticaInvalidaError(f"'{campo}' tiene que ser un número mayor o igual a 0.")
        if self.sec_referencia_kwh_unidad == 0.0 and self.potencia_base_kw == 0.0:
            raise LineaBaseEnergeticaInvalidaError("La línea de base no describe ningún consumo.")
        if self.periodo_referencia_desde >= self.periodo_referencia_hasta:
            raise LineaBaseEnergeticaInvalidaError("El período de referencia termina antes de empezar.")
        if self.congelada_en < self.periodo_referencia_hasta:
            raise LineaBaseEnergeticaInvalidaError(
                "No se puede congelar antes de que termine el período de referencia."
            )
        unidades = self.unidades_producidas
        if unidades is not None and (not isfinite(unidades) or unidades <= 0.0):
            raise LineaBaseEnergeticaInvalidaError("Las unidades producidas tienen que ser mayores a 0.")
        if self.sec_referencia_kwh_unidad > 0.0 and unidades is None:
            raise LineaBaseEnergeticaInvalidaError(
                "Un consumo por unidad necesita las unidades producidas en el período de referencia."
            )
