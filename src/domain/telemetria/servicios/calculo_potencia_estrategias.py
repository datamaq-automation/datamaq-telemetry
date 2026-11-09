"""src/domain/telemetria/servicios/calculo_potencia_estrategias.py — Estrategias puras de dominio M-2 para cálculo de potencia y penalizaciones."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol

from src.domain.telemetria.value_objects import DistribuidoraElectrica, EsquemaPotencia

_CENTAVO = Decimal("0.01")


@dataclass(frozen=True)
class ResultadoCostoPotencia:
    """Resultado del cálculo de costo de potencia según la estrategia tarifaria."""

    costo_potencia_ars: Decimal
    cargo_base_ars: Decimal
    recargo_exceso_ars: Decimal
    exceso_kw: Decimal
    adquirida_max_kw: Decimal
    detalles: dict[str, Decimal | str]


class EstrategiaCalculoPotencia(Protocol):
    """Protocolo formal para estrategias de cálculo de potencia por distribuidora."""

    def calcular(
        self,
        adquirida_punta_kw: Decimal,
        adquirida_fuera_punta_kw: Decimal,
        precio_base: Decimal,
        precio_adquirida: Decimal | None = None,
        precio_fuera_punta: Decimal | None = None,
    ) -> ResultadoCostoPotencia: ...


@dataclass(frozen=True)
class EstrategiaEdesurT3MT:
    """Estrategia de cálculo para Edesur Tarifa T3 MT (esquema capacidad_unica).

    Ecuación:
        Costo_Potencia = (CSC * p_csc) + (Adquirida_max * p_adq) + Recargo_Exceso

    Recargo escalonado Res. ENRE 303/2025:
        - Si Adquirida <= CSC: Recargo = 0.
        - Si Adquirida > CSC y Exceso <= 0.5 * CSC:
            Recargo = 1.5 * (Adquirida - CSC) * p_csc
        - Si Exceso > 0.5 * CSC:
            Recargo = [1.5 * (0.5 * CSC) + 2.0 * (Adquirida - 1.5 * CSC)] * p_csc
    """

    csc_kw: Decimal

    def calcular(
        self,
        adquirida_punta_kw: Decimal,
        adquirida_fuera_punta_kw: Decimal,
        precio_base: Decimal,
        precio_adquirida: Decimal | None = None,
        precio_fuera_punta: Decimal | None = None,
    ) -> ResultadoCostoPotencia:
        p_csc = precio_base
        p_adq = precio_adquirida or Decimal("0.00")
        adquirida_max = max(adquirida_punta_kw, adquirida_fuera_punta_kw)

        cargo_csc = (self.csc_kw * p_csc).quantize(_CENTAVO, rounding=ROUND_HALF_UP)
        cargo_adq = (adquirida_max * p_adq).quantize(_CENTAVO, rounding=ROUND_HALF_UP)
        cargo_base = cargo_csc + cargo_adq

        exceso = max(Decimal("0.00"), adquirida_max - self.csc_kw)
        umbral_50_pct = (Decimal("0.5") * self.csc_kw).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)

        if exceso <= Decimal("0.00"):
            recargo = Decimal("0.00")
        elif exceso <= umbral_50_pct:
            recargo = (Decimal("1.5") * exceso * p_csc).quantize(_CENTAVO, rounding=ROUND_HALF_UP)
        else:
            tramo_1 = Decimal("1.5") * umbral_50_pct * p_csc
            tramo_2 = Decimal("2.0") * (adquirida_max - Decimal("1.5") * self.csc_kw) * p_csc
            recargo = (tramo_1 + tramo_2).quantize(_CENTAVO, rounding=ROUND_HALF_UP)

        costo_total = cargo_base + recargo
        return ResultadoCostoPotencia(
            costo_potencia_ars=costo_total,
            cargo_base_ars=cargo_base,
            recargo_exceso_ars=recargo,
            exceso_kw=exceso,
            adquirida_max_kw=adquirida_max,
            detalles={
                "distribuidora": DistribuidoraElectrica.EDESUR.value,
                "esquema": EsquemaPotencia.CAPACIDAD_UNICA.value,
                "csc_kw": self.csc_kw,
                "precio_csc": p_csc,
                "precio_adquirida": p_adq,
            },
        )


@dataclass(frozen=True)
class EstrategiaEdelapT5M12:
    """Estrategia de cálculo para EDELAP T5M12 (esquema por_franja).

    Suma independiente por franjas horarias con factor de exceso 1.5 sobre cada tramo:
        Punta: (Cp * p_P) + (max(0, D_P - Cp) * 1.5 * p_P)
        Fuera de Punta: (Cfp * p_FP) + (max(0, D_FP - Cfp) * 1.5 * p_FP)
    """

    contratada_punta_kw: Decimal
    contratada_fuera_punta_kw: Decimal
    factor_exceso: Decimal = Decimal("1.5")

    def calcular(
        self,
        adquirida_punta_kw: Decimal,
        adquirida_fuera_punta_kw: Decimal,
        precio_base: Decimal,
        precio_adquirida: Decimal | None = None,
        precio_fuera_punta: Decimal | None = None,
    ) -> ResultadoCostoPotencia:
        p_punta = precio_base
        p_fp = precio_fuera_punta or precio_base

        base_punta = (self.contratada_punta_kw * p_punta).quantize(_CENTAVO, rounding=ROUND_HALF_UP)
        exceso_punta = max(Decimal("0.00"), adquirida_punta_kw - self.contratada_punta_kw)
        recargo_punta = (self.factor_exceso * exceso_punta * p_punta).quantize(_CENTAVO, rounding=ROUND_HALF_UP)

        base_fp = (self.contratada_fuera_punta_kw * p_fp).quantize(_CENTAVO, rounding=ROUND_HALF_UP)
        exceso_fp = max(Decimal("0.00"), adquirida_fuera_punta_kw - self.contratada_fuera_punta_kw)
        recargo_fp = (self.factor_exceso * exceso_fp * p_fp).quantize(_CENTAVO, rounding=ROUND_HALF_UP)

        cargo_base = base_punta + base_fp
        recargo_total = recargo_punta + recargo_fp
        costo_total = cargo_base + recargo_total
        adquirida_max = max(adquirida_punta_kw, adquirida_fuera_punta_kw)

        return ResultadoCostoPotencia(
            costo_potencia_ars=costo_total,
            cargo_base_ars=cargo_base,
            recargo_exceso_ars=recargo_total,
            exceso_kw=exceso_punta + exceso_fp,
            adquirida_max_kw=adquirida_max,
            detalles={
                "distribuidora": DistribuidoraElectrica.EDELAP.value,
                "esquema": EsquemaPotencia.POR_FRANJA.value,
                "contratada_punta_kw": self.contratada_punta_kw,
                "contratada_fuera_punta_kw": self.contratada_fuera_punta_kw,
                "precio_punta": p_punta,
                "precio_fuera_punta": p_fp,
            },
        )


def calcular_penalizacion_reactiva_enre_628(
    kwh_activa: Decimal,
    kvarh_reactiva: Decimal,
    tarifa_kwh_ars: Decimal,
) -> Decimal:
    """Calcula la penalización económica por factor de potencia bajo Res. ENRE 628/2024.

    Criterio normativo:
        cos phi >= 0.95 (tg phi <= 0.329).
        kvarh_limite = kwh_activa * 0.329
        kvarh_excedente = max(0, kvarh_reactiva - kvarh_limite)
        penalizacion_ars = kvarh_excedente * tarifa_kwh_ars
    """
    if kwh_activa <= Decimal("0.00") or tarifa_kwh_ars <= Decimal("0.00"):
        return Decimal("0.00")
    kvarh_limite = (kwh_activa * Decimal("0.329")).quantize(_CENTAVO, rounding=ROUND_HALF_UP)
    kvarh_excedente = max(Decimal("0.00"), kvarh_reactiva - kvarh_limite)
    if kvarh_excedente == Decimal("0.00"):
        return Decimal("0.00")
    return (kvarh_excedente * tarifa_kwh_ars).quantize(_CENTAVO, rounding=ROUND_HALF_UP)
