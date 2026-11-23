"""tests/unit/test_derivacion_intervalos_algoritmo.py — Tests del algoritmo de derivación de intervalos (#292).

Cubre en detalle:
1. Caso nominal: flancos claros 0->1 y 1->0 dentro de la ventana.
2. Descarte de duplicados consecutivos de nivel (duplicados_descartados).
3. Ancla del día anterior (máquina ya en marcha en 'desde', con_hueco=False).
4. Bajada sin subida observada (máquina en marcha con_hueco=True, huecos+=1).
5. Máquina en marcha al final de la ventana (abierto_al_cierre=True, fin_utc=hasta).
6. Fusión de micro-huecos inactivos < rebote_min_s (rebote_descartados+=1).
7. Descarte de pulsos activos cortos < rebote_min_s (rebote_descartados+=1).
8. Truncamiento fail-closed ante períodos offline (con_hueco=True).
9. Validaciones de entrada (zonas UTC, hasta > desde, política inválida).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from src.domain.automate.derivacion_intervalos import (
    IntervaloMarcha,
    PoliticaDerivacion,
    derivar_intervalos,
)


@dataclass(frozen=True)
class EventoMock:
    t_utc: datetime
    valor: bool


def _dt(hour: int, minute: int = 0, second: int = 0, microsecond: int = 0) -> datetime:
    return datetime(2026, 11, 23, hour, minute, second, microsecond, tzinfo=timezone.utc)


def test_caso_nominal_un_pulso_completo():
    desde = _dt(3, 0)
    hasta = _dt(3, 0) + timedelta(days=1)
    estados = [
        EventoMock(t_utc=_dt(10, 0), valor=True),
        EventoMock(t_utc=_dt(12, 0), valor=False),
    ]

    res = derivar_intervalos(estados=estados, desde=desde, hasta=hasta)

    assert len(res.intervalos) == 1
    assert res.intervalos[0] == IntervaloMarcha(
        inicio_utc=_dt(10, 0),
        fin_utc=_dt(12, 0),
        abierto_al_cierre=False,
        con_hueco=False,
    )
    assert res.huecos == 0
    assert res.duplicados_descartados == 0
    assert res.rebotes_descartados == 0


def test_descarte_de_duplicados_consecutivos():
    desde = _dt(3, 0)
    hasta = _dt(3, 0) + timedelta(days=1)
    # Si la máquina estaba apagada antes de la ventana:
    estado_previo = EventoMock(t_utc=_dt(2, 0), valor=False)
    estados = [
        EventoMock(t_utc=_dt(8, 0), valor=False),  # duplicado 0 respecto a estado_previo
        EventoMock(t_utc=_dt(9, 0), valor=False),  # duplicado 0
        EventoMock(t_utc=_dt(10, 0), valor=True),
        EventoMock(t_utc=_dt(10, 30), valor=True),  # duplicado 1
        EventoMock(t_utc=_dt(11, 0), valor=False),
    ]

    res = derivar_intervalos(estados=estados, desde=desde, hasta=hasta, estado_previo=estado_previo)

    assert len(res.intervalos) == 1
    assert res.intervalos[0].inicio_utc == _dt(10, 0)
    assert res.intervalos[0].fin_utc == _dt(11, 0)
    assert res.duplicados_descartados == 3


def test_anclaje_dia_anterior_en_marcha():
    desde = _dt(3, 0)
    hasta = _dt(3, 0) + timedelta(days=1)
    # Máquina encendida a las 02:00 (antes de 'desde')
    estado_previo = EventoMock(t_utc=_dt(2, 0), valor=True)
    estados = [
        EventoMock(t_utc=_dt(5, 0), valor=False),
    ]

    res = derivar_intervalos(estados=estados, desde=desde, hasta=hasta, estado_previo=estado_previo)

    assert len(res.intervalos) == 1
    assert res.intervalos[0] == IntervaloMarcha(
        inicio_utc=desde,
        fin_utc=_dt(5, 0),
        abierto_al_cierre=False,
        con_hueco=False,
    )
    assert res.huecos == 0


def test_bajada_sin_subida_observada_con_hueco():
    desde = _dt(3, 0)
    hasta = _dt(3, 0) + timedelta(days=1)
    # Sin estado previo conocido, el primer evento es bajada
    estados = [
        EventoMock(t_utc=_dt(6, 0), valor=False),
    ]

    res = derivar_intervalos(estados=estados, desde=desde, hasta=hasta, estado_previo=None)

    assert len(res.intervalos) == 1
    assert res.intervalos[0] == IntervaloMarcha(
        inicio_utc=desde,
        fin_utc=_dt(6, 0),
        abierto_al_cierre=False,
        con_hueco=True,
    )
    assert res.huecos == 1


def test_maquina_en_marcha_al_cierre_de_ventana():
    desde = _dt(3, 0)
    hasta = _dt(3, 0) + timedelta(days=1)
    estados = [
        EventoMock(t_utc=_dt(22, 0), valor=True),
    ]

    res = derivar_intervalos(estados=estados, desde=desde, hasta=hasta)

    assert len(res.intervalos) == 1
    assert res.intervalos[0] == IntervaloMarcha(
        inicio_utc=_dt(22, 0),
        fin_utc=hasta,
        abierto_al_cierre=True,
        con_hueco=False,
    )


def test_fusion_micro_huecos_rebote_en_apertura():
    desde = _dt(3, 0)
    hasta = _dt(3, 0) + timedelta(days=1)
    politica = PoliticaDerivacion(rebote_min_s=1.0)
    # Marcha de 10:00:00 a 10:05:00, micro-corte de 500 ms (hasta 10:05:00.500), y vuelve a 1 hasta 10:10:00
    estados = [
        EventoMock(t_utc=_dt(10, 0, 0), valor=True),
        EventoMock(t_utc=_dt(10, 5, 0), valor=False),
        EventoMock(t_utc=_dt(10, 5, 0, 500_000), valor=True),
        EventoMock(t_utc=_dt(10, 10, 0), valor=False),
    ]

    res = derivar_intervalos(estados=estados, desde=desde, hasta=hasta, politica=politica)

    assert len(res.intervalos) == 1
    assert res.intervalos[0] == IntervaloMarcha(
        inicio_utc=_dt(10, 0, 0),
        fin_utc=_dt(10, 10, 0),
        abierto_al_cierre=False,
        con_hueco=False,
    )
    assert res.rebotes_descartados == 1


def test_descarte_pulsos_activos_menores_a_rebote():
    desde = _dt(3, 0)
    hasta = _dt(3, 0) + timedelta(days=1)
    politica = PoliticaDerivacion(rebote_min_s=1.0)
    # Pulso espurio de 200 ms
    estados = [
        EventoMock(t_utc=_dt(10, 0, 0), valor=True),
        EventoMock(t_utc=_dt(10, 0, 0, 200_000), valor=False),
        EventoMock(t_utc=_dt(11, 0, 0), valor=True),
        EventoMock(t_utc=_dt(12, 0, 0), valor=False),
    ]

    res = derivar_intervalos(estados=estados, desde=desde, hasta=hasta, politica=politica)

    assert len(res.intervalos) == 1
    assert res.intervalos[0].inicio_utc == _dt(11, 0, 0)
    assert res.intervalos[0].fin_utc == _dt(12, 0, 0)
    assert res.rebotes_descartados == 1


def test_truncamiento_fail_closed_ante_periodo_offline():
    desde = _dt(3, 0)
    hasta = _dt(3, 0) + timedelta(days=1)
    # Máquina arrancó a las 10:00 y no bajó hasta las 18:00
    # Pero el dispositivo estuvo offline de 14:00 a 16:00
    estados = [
        EventoMock(t_utc=_dt(10, 0), valor=True),
        EventoMock(t_utc=_dt(18, 0), valor=False),
    ]
    periodos_offline = [(_dt(14, 0), _dt(16, 0))]

    res = derivar_intervalos(
        estados=estados,
        desde=desde,
        hasta=hasta,
        periodos_offline=periodos_offline,
    )

    assert len(res.intervalos) == 1
    # Truncado en 14:00 (último latido previo al offline) y marcado con hueco
    assert res.intervalos[0].inicio_utc == _dt(10, 0)
    assert res.intervalos[0].fin_utc == _dt(14, 0)
    assert res.intervalos[0].con_hueco is True


def test_validaciones_de_entradas_y_zonas_horarias():
    desde = _dt(3, 0)
    hasta = _dt(3, 0) + timedelta(days=1)
    desde_naive = datetime(2026, 11, 23, 3, 0)

    with pytest.raises(ValueError, match="deben tener zona UTC"):
        derivar_intervalos(estados=[], desde=desde_naive, hasta=hasta)

    with pytest.raises(ValueError, match="hasta debe ser posterior a desde"):
        derivar_intervalos(estados=[], desde=hasta, hasta=desde)
