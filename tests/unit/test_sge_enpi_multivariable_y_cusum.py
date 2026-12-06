# tests/unit/test_sge_enpi_multivariable_y_cusum.py
"""Tests unitarios para el motor de EnPIs multivariables y CUSUM (ISO 50006, #341 / #342)."""

from __future__ import annotations

import datetime as dt

import pytest

from src.domain.sge.entities import ObservacionVariable, VariableRelevante
from src.domain.sge.servicios.calculador_enpi_multivariable import (
    CalculadorEnpiMultivariableService,
    PuntoObservacionMultivariable,
)


def test_entidades_variables_relevantes():
    """Valida la inmutabilidad y restricciones de VariableRelevante y ObservacionVariable."""
    var = VariableRelevante(
        id="var-prod",
        nombre="Producción Mensual",
        tipo="produccion",
        unidad="tn",
        planta_id="planta-1",
        descripcion="Toneladas netas procesadas en nave principal",
    )
    assert var.id == "var-prod"
    assert var.tipo == "produccion"
    assert var.unidad == "tn"

    obs = ObservacionVariable(
        variable_id="var-prod",
        timestamp=dt.datetime(2026, 11, 1, 0, 0, tzinfo=dt.timezone.utc),
        valor=1250.5,
    )
    assert obs.valor == 1250.5

    # Rechazo de NaN e Infinito
    with pytest.raises(ValueError, match="número real finito"):
        ObservacionVariable(
            variable_id="var-prod",
            timestamp=dt.datetime(2026, 11, 1, 0, 0, tzinfo=dt.timezone.utc),
            valor=float("nan"),
        )


def test_ajuste_enpi_multivariable_dos_variables():
    """Ajusta un modelo EnPI multivariable con dos variables (producción y grados día de enfriamiento).

    Relación simulada: y = 500.0 + 25.0 * produccion + 10.0 * cdd
    """
    datos_base = [
        # (produccion, cdd, consumo_esperado)
        (10.0, 5.0, 500.0 + 250.0 + 50.0),  # 800.0
        (20.0, 10.0, 500.0 + 500.0 + 100.0),  # 1100.0
        (15.0, 8.0, 500.0 + 375.0 + 80.0),  # 955.0
        (30.0, 15.0, 500.0 + 750.0 + 150.0),  # 1400.0
        (25.0, 12.0, 500.0 + 625.0 + 120.0),  # 1245.0
        (18.0, 6.0, 500.0 + 450.0 + 60.0),  # 1010.0
    ]

    observaciones: list[PuntoObservacionMultivariable] = []
    base_time = dt.datetime(2026, 1, 1, 0, 0, tzinfo=dt.timezone.utc)
    for i, (prod, cdd, consumo) in enumerate(datos_base):
        observaciones.append(
            PuntoObservacionMultivariable(
                timestamp=base_time + dt.timedelta(days=i * 30),
                consumo_real_kwh=consumo,
                valores_variables={"prod_tn": prod, "clima_cdd": cdd},
            )
        )

    modelo = CalculadorEnpiMultivariableService.ajustar_modelo(
        observaciones=observaciones,
        variables_ids=["prod_tn", "clima_cdd"],
    )

    assert modelo.es_estadisticamente_valida is True
    assert modelo.coeficiente_r2 >= 0.99
    assert modelo.coeficiente_r2_ajustado >= 0.99
    assert abs(modelo.termino_independiente_c - 500.0) < 1.0
    assert abs(modelo.coeficientes["prod_tn"] - 25.0) < 0.5
    assert abs(modelo.coeficientes["clima_cdd"] - 10.0) < 0.5

    # Predicción teórica
    prediccion = modelo.predecir_consumo_esperado({"prod_tn": 22.0, "clima_cdd": 9.0})
    # 500 + 22*25 + 9*10 = 500 + 550 + 90 = 1140.0
    assert abs(prediccion - 1140.0) < 1.0

    # Desvío energético: Real = 1100 -> Ahorro = Esperado(1140) - Real(1100) = 40
    desvio = modelo.calcular_desvio_energetico(1100.0, {"prod_tn": 22.0, "clima_cdd": 9.0})
    assert desvio == 40.0


def test_ajuste_enpi_multivariable_validaciones_y_errores():
    """Valida los chequeos de robustez y grados de libertad mínimos."""
    base_time = dt.datetime(2026, 1, 1, 0, 0, tzinfo=dt.timezone.utc)
    obs_pocas = [
        PuntoObservacionMultivariable(
            timestamp=base_time,
            consumo_real_kwh=100.0,
            valores_variables={"v1": 1.0, "v2": 2.0},
        ),
        PuntoObservacionMultivariable(
            timestamp=base_time + dt.timedelta(days=1),
            consumo_real_kwh=110.0,
            valores_variables={"v1": 1.5, "v2": 2.5},
        ),
    ]

    # Menos de k + 2 puntos
    with pytest.raises(ValueError, match=r"Se requieren al menos \d+ puntos"):
        CalculadorEnpiMultivariableService.ajustar_modelo(obs_pocas, ["v1", "v2"])

    # Cero variables especificadas
    with pytest.raises(ValueError, match="al menos una variable"):
        CalculadorEnpiMultivariableService.ajustar_modelo(obs_pocas, [])

    # Variable faltante en una observación
    obs_incompleta = [
        PuntoObservacionMultivariable(
            timestamp=base_time + dt.timedelta(days=i),
            consumo_real_kwh=100.0 + i * 10,
            valores_variables={"v1": float(i)},
        )
        for i in range(4)
    ]
    with pytest.raises(ValueError, match="Falta el valor para la variable 'v2'"):
        CalculadorEnpiMultivariableService.ajustar_modelo(obs_incompleta, ["v1", "v2"])


def test_calculo_y_evaluacion_cusum_ahorro_sostenido():
    """Valida la serie CUSUM acumulativa y el diagnóstico de ahorro continuo."""
    base_time = dt.datetime(2026, 1, 1, 0, 0, tzinfo=dt.timezone.utc)

    # 4 observaciones para ajustar modelo simple y = 100 + 10 * x
    obs_ajuste = [
        PuntoObservacionMultivariable(
            timestamp=base_time + dt.timedelta(days=i),
            consumo_real_kwh=100.0 + 10.0 * i,
            valores_variables={"x": float(i)},
        )
        for i in range(1, 5)
    ]
    modelo = CalculadorEnpiMultivariableService.ajustar_modelo(obs_ajuste, ["x"])

    # Serie de seguimiento donde el consumo real es MENOR al esperado en cada período (Ahorro sostenido)
    obs_seguimiento = [
        # Esperado para x=5: 150 -> Real: 130 -> Ahorro: +20 -> CUSUM: 20
        PuntoObservacionMultivariable(
            timestamp=base_time + dt.timedelta(days=5), consumo_real_kwh=130.0, valores_variables={"x": 5.0}
        ),
        # Esperado para x=6: 160 -> Real: 135 -> Ahorro: +25 -> CUSUM: 45
        PuntoObservacionMultivariable(
            timestamp=base_time + dt.timedelta(days=6), consumo_real_kwh=135.0, valores_variables={"x": 6.0}
        ),
        # Esperado para x=7: 170 -> Real: 140 -> Ahorro: +30 -> CUSUM: 75
        PuntoObservacionMultivariable(
            timestamp=base_time + dt.timedelta(days=7), consumo_real_kwh=140.0, valores_variables={"x": 7.0}
        ),
    ]

    serie_cusum = CalculadorEnpiMultivariableService.calcular_cusum(modelo, obs_seguimiento)

    assert len(serie_cusum) == 3
    assert serie_cusum[0].diferencia_ahorro_kwh == 20.0
    assert serie_cusum[0].cusum_acumulado_kwh == 20.0
    assert serie_cusum[1].diferencia_ahorro_kwh == 25.0
    assert serie_cusum[1].cusum_acumulado_kwh == 45.0
    assert serie_cusum[2].diferencia_ahorro_kwh == 30.0
    assert serie_cusum[2].cusum_acumulado_kwh == 75.0

    evaluacion = CalculadorEnpiMultivariableService.evaluar_tendencia_cusum(serie_cusum)
    assert evaluacion["tendencia"] == "ahorro_continuo"
    assert evaluacion["ahorro_acumulado_total_kwh"] == 75.0
    assert "reducción acumulativa" in evaluacion["diagnostico_iso_50006"]


def test_calculo_y_evaluacion_cusum_sobreconsumo():
    """Valida la serie CUSUM cuando la planta consume por encima de la línea de base."""
    base_time = dt.datetime(2026, 1, 1, 0, 0, tzinfo=dt.timezone.utc)
    obs_ajuste = [
        PuntoObservacionMultivariable(
            timestamp=base_time + dt.timedelta(days=i),
            consumo_real_kwh=100.0 + 10.0 * i,
            valores_variables={"x": float(i)},
        )
        for i in range(1, 5)
    ]
    modelo = CalculadorEnpiMultivariableService.ajustar_modelo(obs_ajuste, ["x"])

    obs_degradada = [
        # Esperado para x=5: 150 -> Real: 170 -> Diferencia: -20 -> CUSUM: -20
        PuntoObservacionMultivariable(
            timestamp=base_time + dt.timedelta(days=5), consumo_real_kwh=170.0, valores_variables={"x": 5.0}
        ),
        # Esperado para x=6: 160 -> Real: 190 -> Diferencia: -30 -> CUSUM: -50
        PuntoObservacionMultivariable(
            timestamp=base_time + dt.timedelta(days=6), consumo_real_kwh=190.0, valores_variables={"x": 6.0}
        ),
    ]

    serie_cusum = CalculadorEnpiMultivariableService.calcular_cusum(modelo, obs_degradada)
    assert serie_cusum[-1].cusum_acumulado_kwh == -50.0

    evaluacion = CalculadorEnpiMultivariableService.evaluar_tendencia_cusum(serie_cusum)
    assert evaluacion["tendencia"] == "sobreconsumo_continuo"
    assert evaluacion["ahorro_acumulado_total_kwh"] == -50.0
    assert "sobreconsumo" in evaluacion["diagnostico_iso_50006"]
