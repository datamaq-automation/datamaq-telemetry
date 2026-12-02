"""tests/unit/test_generar_diagnostico_factura.py"""

import pytest

from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.application.use_cases.generar_diagnostico_factura import (
    GenerarDiagnosticoFacturaUseCase,
)


@pytest.fixture
def use_case():
    return GenerarDiagnosticoFacturaUseCase()


def test_detecta_exceso_de_potencia(use_case):
    factura = FacturaParseadaDTO(
        distribuidora="EDELAP",
        potencia_contratada_punta_kw=400,
        potencia_registrada_punta_kw=500,
        total_a_pagar_ars=100000,
    )

    resultado = use_case.ejecutar(factura)

    assert any("supera la contratada" in r for r in resultado.recomendaciones)


def test_calcula_compensacion_reactiva(use_case):
    factura = FacturaParseadaDTO(
        distribuidora="EDELAP",
        cos_phi=0.90,
        potencia_maxima_registrada_kw=500,
        total_a_pagar_ars=100000,
    )

    resultado = use_case.ejecutar(factura)

    assert resultado.potencia_reactiva_compensacion_kvar is not None
    assert resultado.potencia_reactiva_compensacion_kvar > 0
    assert resultado.cos_phi_objetivo == 0.98


def test_no_calcula_compensacion_sin_cos_phi(use_case):
    factura = FacturaParseadaDTO(
        distribuidora="EDELAP",
        potencia_maxima_registrada_kw=500,
        total_a_pagar_ars=100000,
    )

    resultado = use_case.ejecutar(factura)

    assert resultado.potencia_reactiva_compensacion_kvar is None
    assert resultado.ahorro_mensual_estimado_ars is None


def test_informa_recargos_sin_presentarlos_como_ahorro(use_case):
    factura = FacturaParseadaDTO(
        distribuidora="EDELAP",
        recargo_reactiva_ars=12000,
        recargo_exceso_potencia_ars=8000,
        total_a_pagar_ars=100000,
    )

    resultado = use_case.ejecutar(factura)

    assert resultado.ahorro_mensual_estimado_ars is None
    assert "20,000.00" in resultado.resumen_ejecutivo
    assert "no representa un ahorro garantizado" in resultado.resumen_ejecutivo


def test_estima_ahorro_por_exceso_real_normalizado_a_30_dias(use_case):
    factura = FacturaParseadaDTO(
        distribuidora="EDELAP",
        potencia_contratada_punta_kw=400,
        potencia_registrada_punta_kw=500,
        recargo_exceso_potencia_ars=12000,
        dias_facturados=20,
        total_a_pagar_ars=100000,
    )

    resultado = use_case.ejecutar(factura)

    assert resultado.ahorro_mensual_estimado_ars == pytest.approx(18000)
    assert "normalizado a 30" in resultado.resumen_ejecutivo
    assert "no es un ahorro garantizado" in resultado.resumen_ejecutivo


def test_no_estima_ahorro_sin_recargo_explicito(use_case):
    factura = FacturaParseadaDTO(
        distribuidora="EDELAP",
        potencia_contratada_punta_kw=400,
        potencia_registrada_punta_kw=500,
        dias_facturados=20,
        total_a_pagar_ars=100000,
    )

    resultado = use_case.ejecutar(factura)

    assert resultado.ahorro_mensual_estimado_ars is None


def test_no_estima_ahorro_sin_exceso_medido(use_case):
    factura = FacturaParseadaDTO(
        distribuidora="EDELAP",
        potencia_contratada_punta_kw=400,
        potencia_registrada_punta_kw=300,
        recargo_exceso_potencia_ars=12000,
        dias_facturados=20,
        total_a_pagar_ars=100000,
    )

    resultado = use_case.ejecutar(factura)

    assert resultado.ahorro_mensual_estimado_ars is None


def test_no_estima_ahorro_sin_dias_facturados(use_case):
    factura = FacturaParseadaDTO(
        distribuidora="EDELAP",
        potencia_contratada_punta_kw=400,
        potencia_registrada_punta_kw=500,
        recargo_exceso_potencia_ars=12000,
        total_a_pagar_ars=100000,
    )

    resultado = use_case.ejecutar(factura)

    assert resultado.ahorro_mensual_estimado_ars is None


def test_rechaza_cos_phi_invalido(use_case):
    factura = FacturaParseadaDTO(
        distribuidora="EDELAP",
        cos_phi=1.2,
        total_a_pagar_ars=100000,
    )

    with pytest.raises(ValueError, match="coseno phi"):
        use_case.ejecutar(factura)
