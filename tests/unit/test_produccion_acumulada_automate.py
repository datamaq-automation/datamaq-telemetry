"""tests/unit/test_produccion_acumulada_automate.py — Producción derivada del contador acumulado (#546).

DATOS SINTÉTICOS: ninguna secuencia sale de una captura del equipo.
"""

from datetime import datetime, timedelta, timezone

import pytest

from src.domain.automate.entities import LecturaVariableAutomate
from src.domain.automate.produccion import calcular_produccion
from src.domain.automate.servicios import a_nivel, interpretar_valor
from src.domain.automate.value_objects import VariablesAutomate

BASE = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)


def _l(segundos: int, valor: float) -> LecturaVariableAutomate:
    return LecturaVariableAutomate("dev", 101, BASE + timedelta(seconds=segundos), valor, BASE)


def _unidades(*lecturas: LecturaVariableAutomate, desde: int = 0) -> float:
    return calcular_produccion(lecturas, BASE + timedelta(seconds=desde)).unidades


def test_suma_los_incrementos_y_la_primera_lectura_es_la_base() -> None:
    assert _unidades(_l(0, 500), _l(30, 503), _l(60, 510)) == 10


def test_el_orden_de_llegada_no_cambia_el_resultado() -> None:
    assert _unidades(_l(60, 510), _l(0, 500), _l(30, 503)) == 10


def test_un_corte_no_pierde_unidades_porque_el_total_es_acumulado() -> None:
    assert _unidades(_l(0, 500), _l(3600, 900)) == 400


def test_un_reinicio_del_contador_suma_lo_contado_desde_cero() -> None:
    resultado = calcular_produccion([_l(0, 500), _l(30, 505), _l(60, 3), _l(90, 8)], BASE)
    assert (resultado.unidades, resultado.reinicios, resultado.retrocesos) == (13, 1, 0)


def test_un_retroceso_chico_no_suma_el_total_otra_vez() -> None:
    resultado = calcular_produccion([_l(0, 1000), _l(30, 990), _l(60, 995)], BASE)
    assert (resultado.unidades, resultado.reinicios, resultado.retrocesos) == (0, 0, 1)


@pytest.mark.parametrize(("vuelta", "esperado"), [(1000, 0), (1005, 5)])
def test_la_recuperacion_de_un_retroceso_no_cuenta_dos_veces(vuelta: int, esperado: int) -> None:
    assert _unidades(_l(0, 1000), _l(30, 990), _l(60, vuelta)) == esperado


def test_un_retroceso_anterior_a_la_ventana_no_baja_la_base() -> None:
    lecturas = (_l(0, 1000), _l(30, 990), _l(60, 1005))
    resultado = calcular_produccion(lecturas, BASE + timedelta(seconds=45))

    assert resultado.unidades == 5
    assert resultado.base is not None and resultado.base.valor == 1000


@pytest.mark.parametrize("primero", [5, 6])
def test_dos_valores_en_el_mismo_segundo_cuentan_igual_en_cualquier_orden(primero: int) -> None:
    segundo = 11 - primero
    assert _unidades(_l(0, 4), _l(30, primero), _l(30, segundo)) == 2


def test_reinicio_dentro_del_mismo_segundo_no_infla_la_cuenta() -> None:
    resultado = calcular_produccion([_l(0, 999), _l(30, 0), _l(30, 1000)], BASE)
    assert (resultado.unidades, resultado.reinicios) == (1, 1)


def test_dos_ventanas_contiguas_suman_la_ventana_completa() -> None:
    lecturas = [_l(0, 10), _l(30, 15), _l(60, 22), _l(90, 30)]
    primera = _unidades(*[x for x in lecturas if x.t_utc < BASE + timedelta(seconds=60)])
    segunda = _unidades(*lecturas, desde=60)
    assert (primera, segunda, primera + segunda) == (5, 15, _unidades(*lecturas))


def test_sin_lecturas_no_hay_produccion() -> None:
    assert calcular_produccion([], BASE).lecturas == 0


@pytest.mark.parametrize(("entrada", "esperado"), [("12", 12.0), (" 12.5 ", 12.5), (3, 3.0), (True, 1.0)])
def test_v_numerico_como_texto_se_acepta(entrada: object, esperado: float) -> None:
    assert interpretar_valor(entrada) == esperado


@pytest.mark.parametrize("entrada", ["", "on", "1,5", "1_000", "nan", "inf", "1e999", None, [1], float("nan")])
def test_v_no_interpretable_es_none(entrada: object) -> None:
    assert interpretar_valor(entrada) is None


def test_nivel_digital_como_texto() -> None:
    assert (a_nivel("1"), a_nivel("0"), a_nivel("2")) == (True, False, None)


def test_variables_digitales_desde_texto_y_validacion() -> None:
    variables = VariablesAutomate(digitales=VariablesAutomate.interpretar_digitales("7:3, 8:4"))
    assert (variables.canal_de(7), variables.canal_de(101), variables.es_acumulado(105)) == (3, None, True)
    for invalido in ("7", "7:13", "101:1", "7:1,7:2"):
        with pytest.raises(ValueError):
            VariablesAutomate(digitales=VariablesAutomate.interpretar_digitales(invalido))
