"""tests/unit/test_estrategias_potencia.py — Tests de estrategias de potencia M-2 y penalización ENRE 628."""

from decimal import Decimal

from src.domain.telemetria.entities import NodoUnifilar
from src.domain.telemetria.servicios.calculo_potencia_estrategias import (
    EstrategiaEdelapT5M12,
    EstrategiaEdesurT3MT,
    calcular_penalizacion_reactiva_enre_628,
)
from src.domain.telemetria.value_objects import (
    TipoNodoUnifilar,
)


def test_esquema_acometida_y_nodo_unifilar():
    nodo_acometida = NodoUnifilar(
        id="node-acometida-test",
        planta_id="planta-durax",
        nombre="Acometida MT",
        tipo=TipoNodoUnifilar.ACOMETIDA,
        tension_nominal_v=13200.0,
        distribuidora="edesur",
        esquema_potencia="capacidad_unica",
        capacidad_convenida_kw=848.4,
    )
    esquema = nodo_acometida.esquema_acometida
    assert esquema is not None
    assert esquema.distribuidora == "edesur"
    assert esquema.esquema_potencia == "capacidad_unica"
    assert esquema.capacidad_convenida_kw == 848.4

    nodo_trafo = NodoUnifilar(
        id="node-trafo-test",
        planta_id="planta-durax",
        nombre="Transformador 1",
        tipo=TipoNodoUnifilar.TRANSFORMADOR,
        tension_nominal_v=380.0,
    )
    assert nodo_trafo.esquema_acometida is None


def test_estrategia_edesur_sin_exceso():
    est = EstrategiaEdesurT3MT(csc_kw=Decimal("848.40"))
    res = est.calcular(
        adquirida_punta_kw=Decimal("700.00"),
        adquirida_fuera_punta_kw=Decimal("750.00"),
        precio_base=Decimal("4000.00"),
        precio_adquirida=Decimal("6000.00"),
    )
    # Cargo CSC = 848.40 * 4000 = 3,393,600.00
    # Cargo Adquirida = 750.00 * 6000 = 4,500,000.00
    # Recargo = 0.00
    # Total = 7,893,600.00
    assert res.exceso_kw == Decimal("0.00")
    assert res.recargo_exceso_ars == Decimal("0.00")
    assert res.cargo_base_ars == Decimal("7893600.00")
    assert res.costo_potencia_ars == Decimal("7893600.00")


def test_estrategia_edesur_exceso_menor_o_igual_50_porciento():
    # Caso Durax liquidación real julio 2025:
    # CSC = 848.40 kW, Adquirida = 930.00 kW
    # Exceso = 81.60 kW <= 424.20 kW (50% CSC)
    # p_csc = 508010.91 / (1.5 * 81.60) = 4150.415931...
    p_csc = Decimal("4150.41593137")
    est = EstrategiaEdesurT3MT(csc_kw=Decimal("848.40"))
    res = est.calcular(
        adquirida_punta_kw=Decimal("930.00"),
        adquirida_fuera_punta_kw=Decimal("910.00"),
        precio_base=p_csc,
        precio_adquirida=Decimal("6767.914"),
    )
    assert res.exceso_kw == Decimal("81.60")
    # Recargo = 1.5 * 81.60 * 4150.41593137 = 508010.91
    assert res.recargo_exceso_ars == Decimal("508010.91")


def test_estrategia_edesur_exceso_mayor_50_porciento_escalonado():
    # Res. ENRE 303/2025:
    # CSC = 800 kW, 50% = 400 kW. Umbral = 1200 kW.
    # Adquirida = 1400 kW. Exceso = 600 kW > 400 kW.
    # Tramo 1: 1.5 * 400 * p_csc = 600 * p_csc
    # Tramo 2: 2.0 * (1400 - 1200) * p_csc = 400 * p_csc
    # Recargo total = 1000 * p_csc
    p_csc = Decimal("5000.00")
    est = EstrategiaEdesurT3MT(csc_kw=Decimal("800.00"))
    res = est.calcular(
        adquirida_punta_kw=Decimal("1400.00"),
        adquirida_fuera_punta_kw=Decimal("1000.00"),
        precio_base=p_csc,
        precio_adquirida=Decimal("0.00"),
    )
    assert res.exceso_kw == Decimal("600.00")
    assert res.recargo_exceso_ars == Decimal("5000000.00")
    assert res.costo_potencia_ars == Decimal("9000000.00")


def test_estrategia_edelap_t5m12_con_exceso():
    est = EstrategiaEdelapT5M12(
        contratada_punta_kw=Decimal("800.00"),
        contratada_fuera_punta_kw=Decimal("850.00"),
        factor_exceso=Decimal("1.5"),
    )
    # Adquirida punta = 900 (exceso 100 kW)
    # Adquirida fuera punta = 950 (exceso 100 kW)
    # p_punta = 6000, p_fp = 5000
    res = est.calcular(
        adquirida_punta_kw=Decimal("900.00"),
        adquirida_fuera_punta_kw=Decimal("950.00"),
        precio_base=Decimal("6000.00"),
        precio_fuera_punta=Decimal("5000.00"),
    )
    # Base punta = 800 * 6000 = 4,800,000
    # Recargo punta = 1.5 * 100 * 6000 = 900,000
    # Base fp = 850 * 5000 = 4,250,000
    # Recargo fp = 1.5 * 100 * 5000 = 750,000
    assert res.cargo_base_ars == Decimal("9050000.00")
    assert res.recargo_exceso_ars == Decimal("1650000.00")
    assert res.costo_potencia_ars == Decimal("10700000.00")


def test_penalizacion_reactiva_enre_628_conforme():
    # cos phi = 0.96 -> tg phi ≈ 0.291 <= 0.329
    # Activa = 100,000 kWh, Reactiva = 28,000 kVArh
    # Límite = 100,000 * 0.329 = 32,900 kVArh
    # Exceso = 0 -> Penalización = 0.00
    penalizacion = calcular_penalizacion_reactiva_enre_628(
        kwh_activa=Decimal("100000.00"),
        kvarh_reactiva=Decimal("28000.00"),
        tarifa_kwh_ars=Decimal("50.00"),
    )
    assert penalizacion == Decimal("0.00")


def test_penalizacion_reactiva_enre_628_no_conforme():
    # Activa = 100,000 kWh, Reactiva = 42,900 kVArh
    # Límite = 32,900 kVArh
    # Exceso = 10,000 kVArh
    # Tarifa = 50.00 $/kWh -> Penalización = 500,000.00 ARS
    penalizacion = calcular_penalizacion_reactiva_enre_628(
        kwh_activa=Decimal("100000.00"),
        kvarh_reactiva=Decimal("42900.00"),
        tarifa_kwh_ars=Decimal("50.00"),
    )
    assert penalizacion == Decimal("500000.00")
