"""tests/unit/test_calculador_coherencia.py — Tests del servicio de cálculo de coherencia fasorial."""

import pytest

from src.domain.telemetria.servicios.calculador_coherencia import (
    CalculadorCoherenciaService,
    CoherenciaDispositivo,
)


def test_coherencia_dispositivo_entity():
    cd = CoherenciaDispositivo(
        dispositivo_id="dev-pm-01",
        error_promedio_pct=2.45,
        vigencia_dias=7,
    )
    assert cd.dispositivo_id == "dev-pm-01"
    assert cd.error_promedio_pct == 2.45
    assert cd.vigencia_dias == 7


def test_calcular_coherencia_promedio_lista_vacia():
    assert CalculadorCoherenciaService.calcular_coherencia_promedio([]) == 0.0


def test_calcular_coherencia_promedio_valores_normales():
    errores = [2.0, 4.0, 6.0]
    promedio = CalculadorCoherenciaService.calcular_coherencia_promedio(errores)
    assert promedio == pytest.approx(4.0)


def test_evaluar_degradacion_baseline_cero_con_error_hoy():
    degradado, cambio = CalculadorCoherenciaService.evaluar_degradacion(promedio_hoy=3.5, baseline_7d=0.0)
    assert degradado is True
    assert cambio == 100.0


def test_evaluar_degradacion_baseline_cero_sin_error_hoy():
    degradado, cambio = CalculadorCoherenciaService.evaluar_degradacion(promedio_hoy=0.0, baseline_7d=0.0)
    assert degradado is False
    assert cambio == 0.0


def test_evaluar_degradacion_supera_umbral_veinte_porciento():
    # Baseline 10.0 -> hoy 15.0 (+50%)
    degradado, cambio = CalculadorCoherenciaService.evaluar_degradacion(promedio_hoy=15.0, baseline_7d=10.0)
    assert degradado is True
    assert cambio == pytest.approx(50.0)


def test_evaluar_degradacion_no_supera_umbral_veinte_porciento():
    # Baseline 10.0 -> hoy 11.5 (+15%)
    degradado, cambio = CalculadorCoherenciaService.evaluar_degradacion(promedio_hoy=11.5, baseline_7d=10.0)
    assert degradado is False
    assert cambio == pytest.approx(15.0)


def test_evaluar_degradacion_mejora_o_negativo():
    # Baseline 10.0 -> hoy 5.0 (-50%)
    degradado, cambio = CalculadorCoherenciaService.evaluar_degradacion(promedio_hoy=5.0, baseline_7d=10.0)
    assert degradado is False
    assert cambio == pytest.approx(-50.0)
