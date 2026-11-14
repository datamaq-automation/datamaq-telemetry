"""tests/unit/test_analizador_fasorial.py — Pruebas unitarias para AnalizadorFasorialService (R7 y R8)."""

import math

import pytest

from src.domain.telemetria.entities import MedicionFase
from src.domain.telemetria.servicios.analizador_fasorial import (
    AnalizadorFasorialService,
    EvaluacionRotacionFase,
)
from src.domain.telemetria.value_objects import (
    Corriente,
    PotenciaActiva,
    PotenciaReactiva,
    Tension,
)


def test_potencia_aparente_vectorial_fundamental_consistencia():
    """R7: Validar que el cálculo de potencia aparente vectorial fundamental por fase

    corresponde a math.sqrt(p**2 + q**2) (definición Budeanu / fundamental),
    distinguiéndose de la potencia aparente total con distorsión armónica S = V * I.
    """
    p_val = 3000.0
    q_val = 4000.0
    fase = MedicionFase(
        tension=Tension(230.0),
        corriente=Corriente(25.0),  # V * I = 5750 VA (aparente total con armónicos)
        potencia_activa=PotenciaActiva(p_val),
        potencia_reactiva=PotenciaReactiva(q_val),
    )

    eval_fase = AnalizadorFasorialService.evaluar_fase(fase)

    # S_vectorial fundamental = sqrt(3000^2 + 4000^2) = 5000.0 VA
    s_esperado = math.sqrt(p_val**2 + q_val**2)
    assert eval_fase.potencia_aparente_vectorial_va == pytest.approx(s_esperado, abs=0.1)
    assert eval_fase.potencia_aparente_vectorial_va == pytest.approx(5000.0, abs=0.1)
    assert eval_fase.potencia_activa_w == pytest.approx(3000.0)
    assert eval_fase.potencia_reactiva_var == pytest.approx(4000.0)
    assert eval_fase.fp_original == pytest.approx(3000.0 / 5000.0, abs=0.01)


def test_campos_y_rotulaciones_reflejan_caracter_orientativo():
    """R8: La entidad EvaluacionRotacionFase debe rotular su sugerencia como

    diagnóstico orientativo de software (requiere verificación física de campo antes de intervenir conexionado),
    previniendo rotaciones espurias ante cargas capacitivas o bancos energizados (caso Trafo 2).
    """
    fase = MedicionFase(
        tension=Tension(220.0),
        corriente=Corriente(10.0),
        potencia_activa=PotenciaActiva(2000.0),
        potencia_reactiva=PotenciaReactiva(-1000.0),
    )

    eval_fase = AnalizadorFasorialService.evaluar_fase(fase)

    advertencia_esperada = (
        "diagnóstico orientativo de software (requiere verificación física de campo antes de intervenir conexionado)"
    )
    assert eval_fase.caracter_sugerencia == advertencia_esperada
    assert "diagnóstico orientativo de software" in EvaluacionRotacionFase.__doc__ or ""
    assert "verificación física de campo" in EvaluacionRotacionFase.__doc__ or ""


def test_fase_incompleta_potencia_aparente_es_none_y_mantiene_rotulacion():
    """Si no hay lecturas de potencia activa o reactiva, la potencia aparente vectorial

    es None pero la rotulación orientativa persiste en la entidad.
    """
    fase = MedicionFase(
        tension=Tension(220.0),
        corriente=Corriente(0.0),
        potencia_activa=None,
        potencia_reactiva=None,
    )

    eval_fase = AnalizadorFasorialService.evaluar_fase(fase)

    assert eval_fase.potencia_aparente_vectorial_va is None
    assert "diagnóstico orientativo de software" in eval_fase.caracter_sugerencia
