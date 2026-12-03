"""tests/unit/test_recomendar_capacidad_convenida.py — Tests del caso de uso RecomendarCapacidadConvenidaUseCase."""

from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from src.application.use_cases.recomendar_capacidad_convenida import (
    RecomendarCapacidadConvenidaUseCase,
)
from src.domain.telemetria.entities import NodoUnifilar, Planta
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.factura_distribuidora import FacturaDistribuidora
from src.domain.telemetria.value_objects import TipoNodoUnifilar


def _facturas_sinteticas_edesur_t3() -> list[FacturaDistribuidora]:
    """12 liquidaciones mensuales sintéticas T3 capacidad única con óptimo en ~930 kW."""
    demandas_kw = [820.0, 845.0, 860.0, 880.0, 900.0, 915.0, 928.0, 932.0, 950.0, 970.0, 990.0, 1020.0]
    facturas: list[FacturaDistribuidora] = []
    for mes, dem in enumerate(demandas_kw, start=1):
        recargo = Decimal(str(round(max(0.0, dem - 848.4) * 3_500.0, 2)))
        potencia = Decimal("1200000.00")
        energia = Decimal("2500000.00")
        otros = Decimal("800000.00")
        facturas.append(
            FacturaDistribuidora(
                distribuidora="edesur",
                organizacion_id="durax",
                planta_id="durax_avellaneda",
                acometida_id="node-acometida-durax",
                periodo_facturacion=f"2025-{mes:02d}",
                csc_kw=Decimal("848.4"),
                adquirida_kw=Decimal(str(dem)),
                cargos_potencia_ars=potencia,
                cargos_energia_ars=energia,
                recargo_exceso_ars=recargo,
                otros_cargos_impuestos_ars=otros,
                total_facturado_ars=potencia + energia + recargo + otros,
                metodo_ingesta="manual",
                numero_liquidacion=f"0001-{mes:08d}",
            )
        )
    return facturas


def _facturas_sinteticas_edelap_por_franja() -> list[FacturaDistribuidora]:
    """12 facturas mensuales sintéticas EDELAP esquema por franja (punta / fuera de punta)."""
    puntas = [760.0, 780.0, 795.0, 810.0, 825.0, 840.0, 850.0, 860.0, 870.0, 885.0, 900.0, 920.0]
    facturas: list[FacturaDistribuidora] = []
    for mes, p_punta in enumerate(puntas, start=1):
        recargo = Decimal(str(round(max(0.0, p_punta - 800.0) * 3_200.0, 2)))
        potencia = Decimal("1400000.00")
        energia = Decimal("2800000.00")
        otros = Decimal("800000.00")
        facturas.append(
            FacturaDistribuidora(
                distribuidora="edelap",
                organizacion_id="upp",
                planta_id="upp_la_plata",
                acometida_id="node-acometida-upp",
                periodo_facturacion=f"2025-{mes:02d}",
                csc_kw=Decimal("800.0"),
                adquirida_kw=Decimal(str(p_punta)),
                cargos_potencia_ars=potencia,
                cargos_energia_ars=energia,
                recargo_exceso_ars=recargo,
                otros_cargos_impuestos_ars=otros,
                total_facturado_ars=potencia + energia + recargo + otros,
                metodo_ingesta="manual",
                numero_liquidacion=f"0002-{mes:08d}",
            )
        )
    return facturas


def test_recomendar_csc_durax_edesur_t3():
    facturas_durax = _facturas_sinteticas_edesur_t3()

    mock_repo_facturas = MagicMock()
    mock_repo_facturas.listar_por_planta.return_value = facturas_durax

    mock_repo_org = MagicMock()
    mock_repo_org.obtener_planta_por_id.return_value = Planta(
        id="durax_avellaneda",
        organizacion_id="durax",
        nombre="Durax Avellaneda",
    )
    mock_repo_org.obtener_nodos_unifilar.return_value = [
        NodoUnifilar(
            id="node-acometida-durax",
            planta_id="durax_avellaneda",
            nombre="Acometida MT",
            tipo=TipoNodoUnifilar.ACOMETIDA,
            tension_nominal_v=13200.0,
            distribuidora="edesur",
            esquema_potencia="capacidad_unica",
            capacidad_convenida_kw=848.4,
        )
    ]

    use_case = RecomendarCapacidadConvenidaUseCase(mock_repo_facturas, mock_repo_org)
    resultado = use_case.ejecutar("durax_avellaneda")

    assert resultado.planta_id == "durax_avellaneda"
    assert resultado.distribuidora == "edesur"
    assert resultado.esquema_potencia == "capacidad_unica"
    assert resultado.csc_actual_kw == 848.4
    assert resultado.csc_recomendada_kw == 900.0
    assert resultado.ahorro_anual_estimado_ars >= 0.0
    assert resultado.meses_analizados == 12
    assert "Escenario Técnico Sugerido" in resultado.descargo_legal


def test_recomendar_csc_upp_edelap_por_franja():
    facturas_upp = _facturas_sinteticas_edelap_por_franja()

    mock_repo_facturas = MagicMock()
    mock_repo_facturas.listar_por_planta.return_value = facturas_upp

    mock_repo_org = MagicMock()
    mock_repo_org.obtener_planta_por_id.return_value = Planta(
        id="upp_la_plata",
        organizacion_id="upp",
        nombre="UPP La Plata",
    )
    mock_repo_org.obtener_nodos_unifilar.return_value = [
        NodoUnifilar(
            id="node-acometida-upp",
            planta_id="upp_la_plata",
            nombre="Acometida MT",
            tipo=TipoNodoUnifilar.ACOMETIDA,
            tension_nominal_v=13200.0,
            distribuidora="edelap",
            esquema_potencia="por_franja",
            potencia_contratada_punta_kw=800.0,
            potencia_contratada_fuera_punta_kw=850.0,
        )
    ]

    use_case = RecomendarCapacidadConvenidaUseCase(mock_repo_facturas, mock_repo_org)
    resultado = use_case.ejecutar("upp_la_plata")

    assert resultado.planta_id == "upp_la_plata"
    assert resultado.distribuidora == "edelap"
    assert resultado.esquema_potencia == "por_franja"
    assert resultado.csc_recomendada_punta_kw is not None
    assert resultado.csc_recomendada_fuera_punta_kw is not None
    assert resultado.meses_analizados == 12
    assert "Escenario Técnico Sugerido" in resultado.descargo_legal


def test_recomendar_csc_planta_no_encontrada():
    mock_repo_facturas = MagicMock()
    mock_repo_org = MagicMock()
    mock_repo_org.obtener_planta_por_id.return_value = None

    use_case = RecomendarCapacidadConvenidaUseCase(mock_repo_facturas, mock_repo_org)
    with pytest.raises(PlantaNoEncontradaError):
        use_case.ejecutar("planta-inexistente")


def test_recomendar_csc_sin_facturas():
    mock_repo_facturas = MagicMock()
    mock_repo_facturas.listar_por_planta.return_value = []

    mock_repo_org = MagicMock()
    mock_repo_org.obtener_planta_por_id.return_value = Planta(
        id="planta-sin-facturas",
        organizacion_id="org1",
        nombre="Planta Sin Facturas",
    )
    mock_repo_org.obtener_nodos_unifilar.return_value = [
        NodoUnifilar(
            id="node-acometida",
            planta_id="planta-sin-facturas",
            nombre="Acometida",
            tipo=TipoNodoUnifilar.ACOMETIDA,
            tension_nominal_v=380.0,
            capacidad_convenida_kw=500.0,
        )
    ]

    use_case = RecomendarCapacidadConvenidaUseCase(mock_repo_facturas, mock_repo_org)
    resultado = use_case.ejecutar("planta-sin-facturas")

    assert resultado.csc_actual_kw == 500.0
    assert resultado.csc_recomendada_kw == 500.0
    assert resultado.ahorro_anual_estimado_ars == 0.0
    assert resultado.meses_analizados == 0
