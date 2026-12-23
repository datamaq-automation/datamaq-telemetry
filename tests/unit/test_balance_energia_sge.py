"""tests/unit/test_balance_energia_sge.py — Pruebas para balance de energía en TGBT según ISO 50001 §6.3."""

import pytest

from src.domain.sge.servicios.balance_energia import (
    BalanceEnergiaService,
    EstadoBalanceEnergia,
)


def test_balance_energia_normal_con_perdidas_tecnicas():
    """Un TGBT con 1000 kWh y 970 kWh en seccionales tiene un residual de 3% (admisible por pérdidas)."""
    e_padre = 1000.0
    e_hijos = [500.0, 320.0, 150.0]  # Suma = 970 kWh

    bal = BalanceEnergiaService.evaluar_balance(
        energia_padre_kwh=e_padre,
        energias_hijos_kwh=e_hijos,
    )

    assert bal.estado == EstadoBalanceEnergia.CONCILIADO_NORMAL
    assert bal.es_auditable_iso50001 is True
    assert bal.residual_kwh == pytest.approx(30.0)
    assert bal.residual_porcentual == pytest.approx(0.03)


def test_balance_energia_con_desbalance_critico_alerta_fuga():
    """Si el residual supera el 10%, se denuncia desbalance crítico (carga no medida o fuga)."""
    e_padre = 1000.0
    e_hijos = [400.0, 300.0, 150.0]  # Suma = 850 kWh -> 15% residual

    bal = BalanceEnergiaService.evaluar_balance(
        energia_padre_kwh=e_padre,
        energias_hijos_kwh=e_hijos,
    )

    assert bal.estado == EstadoBalanceEnergia.DESBALANCE_CRITICO
    assert bal.es_auditable_iso50001 is False
    assert bal.residual_kwh == pytest.approx(150.0)


def test_balance_energia_con_sobreconteo_detecta_error_metrologico():
    """Si los hijos suman más que el padre, hay sobreconteo o error de relación de TI."""
    e_padre = 1000.0
    e_hijos = [600.0, 500.0]  # Suma = 1100 kWh

    bal = BalanceEnergiaService.evaluar_balance(
        energia_padre_kwh=e_padre,
        energias_hijos_kwh=e_hijos,
    )

    assert bal.estado == EstadoBalanceEnergia.SOBRECONTEO
    assert "Revisar TI" not in bal.detalle and bal.detalle.endswith("Si se repite, avisanos.")
    assert bal.es_auditable_iso50001 is False
    assert bal.residual_kwh == pytest.approx(-100.0)


def test_balance_energia_con_armonicos_elevados_explica_perdidas():
    """Un residual del 6% con THD_I del 22% se cataloga como pérdidas por armónicos (umbral interno)."""
    e_padre = 1000.0
    e_hijos = [500.0, 440.0]  # Suma = 940 kWh -> 6% residual
    thd_i = 22.5  # % > 15% (umbral interno)

    bal = BalanceEnergiaService.evaluar_balance(
        energia_padre_kwh=e_padre,
        energias_hijos_kwh=e_hijos,
        thd_i_promedio_pct=thd_i,
    )

    assert bal.estado == EstadoBalanceEnergia.PERDIDAS_ELEVADAS_POR_ARMONICOS
    assert bal.es_auditable_iso50001 is True
    assert "distorsión armónica" in bal.detalle
    assert bal.thd_i_promedio_pct == pytest.approx(22.5)


@pytest.mark.parametrize("energia_padre", [0.0, -1.0])
def test_sin_energia_de_cabecera_no_afirma_conformidad_ni_auditoria(energia_padre):
    """R5 (capa 1): sin lectura de cabecera no hay balance. No puede salir CONCILIADO_NORMAL ni auditable ISO 50001."""
    resultado = BalanceEnergiaService.evaluar_balance(energia_padre, [10.0, 20.0])

    assert resultado.estado == EstadoBalanceEnergia.SIN_DATOS
    assert resultado.es_auditable_iso50001 is False


def test_balance_energia_con_hijo_negativo_no_trunca_a_cero_y_advierte():
    """R6: un hijo con energía negativa (-30 kWh) no debe truncarse a 0; debe computar la suma real (970 kWh),

    marcar es_auditable_iso50001 como False y advertir lecturas negativas en subcircuitos.
    """
    e_padre = 1000.0
    e_hijos = [1000.0, -30.0]  # Suma real = 970 kWh. Con max(0, h) truncaba a 1000 kWh.

    bal = BalanceEnergiaService.evaluar_balance(
        energia_padre_kwh=e_padre,
        energias_hijos_kwh=e_hijos,
    )

    # La suma real no trunca a 0: 1000 + (-30) = 970
    assert bal.energia_hijos_sumada_kwh == pytest.approx(970.0)
    assert bal.residual_kwh == pytest.approx(30.0)
    # Aunque residual_pct (3%) entraría en CONCILIADO_NORMAL, no es auditable para ISO 50001
    assert bal.es_auditable_iso50001 is False
    assert "lecturas negativas en subcircuitos" in bal.detalle
    assert "medición anómala en submedición" in bal.detalle
