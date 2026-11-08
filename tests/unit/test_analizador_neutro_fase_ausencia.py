"""tests/unit/test_analizador_neutro_fase_ausencia.py — #115: el ángulo de fase distingue ausencia (None) de valor cero.

Antes, `_calc_phi` usaba `if p and q`: con P=0 (carga puramente reactiva) devolvía 0° en vez de 90°
y la corriente de neutro estimada salía mal. Acá la carga R es puramente reactiva y las fases S y T
están presentes, así que el resultado depende del ángulo de R.
"""

import cmath
import math

from src.domain.telemetria.services import AnalizadorCalidadEnergiaService


def _in_esperada(ir: float, phi_r: float, is_: float, phi_s: float, it: float, phi_t: float) -> float:
    """Suma fasorial de Kirchhoff con ángulos explícitos (mismas referencias que el analizador)."""
    th_r, th_s, th_t = 0.0, -2.0 * math.pi / 3.0, 2.0 * math.pi / 3.0
    total = cmath.rect(ir, th_r - phi_r) + cmath.rect(is_, th_s - phi_s) + cmath.rect(it, th_t - phi_t)
    return round(abs(total), 2)


def test_carga_puramente_reactiva_en_r_cuenta_el_angulo_de_90_grados():
    # R: P=0, Q=100 -> phi_r = +90°. S: P=100, Q=0 -> phi_s = 0°. T apagada.
    resultado = AnalizadorCalidadEnergiaService.calcular_corriente_neutro(
        ir=100.0, is_=100.0, it=0.0, pr=0.0, ps=100.0, pt=0.0, qr=100.0, qs=0.0, qt=0.0
    )
    assert resultado is not None
    assert resultado.amperios == _in_esperada(100.0, math.pi / 2, 100.0, 0.0, 0.0, 0.0)
    # Con el bug (phi_r = 0) el neutro daba 100 A; con el ángulo correcto da ~193.2 A.
    assert resultado.amperios != 100.0


def test_p_cero_no_es_ausencia_aunque_q_sea_cero_y_fase_exista():
    # P=0 y Q=0 (ángulo 0 válido): el resultado coincide con phi=0.
    con_ceros = AnalizadorCalidadEnergiaService.calcular_corriente_neutro(
        ir=100.0, is_=100.0, it=0.0, pr=0.0, ps=100.0, pt=0.0, qr=0.0, qs=0.0, qt=0.0
    )
    assert con_ceros is not None
    assert con_ceros.amperios == _in_esperada(100.0, 0.0, 100.0, 0.0, 0.0, 0.0)


def test_p_ausente_usa_angulo_cero_como_respaldo():
    # Sin P de R (None): no hay ángulo medido, se usa 0 aunque haya Q.
    con_none = AnalizadorCalidadEnergiaService.calcular_corriente_neutro(
        ir=100.0, is_=100.0, it=0.0, pr=None, ps=100.0, pt=0.0, qr=100.0, qs=0.0, qt=0.0
    )
    sin_q = AnalizadorCalidadEnergiaService.calcular_corriente_neutro(
        ir=100.0, is_=100.0, it=0.0, pr=0.0, ps=100.0, pt=0.0, qr=0.0, qs=0.0, qt=0.0
    )
    assert con_none is not None and sin_q is not None
    assert con_none.amperios == sin_q.amperios
