# tests/unit/test_fase_parser.py
import math
from datetime import datetime, timezone

from src.application.mappers.fase_parser import aplicar_configuracion_ti, parse_timestamp
from src.domain.telemetria.entities import MedicionFase
from src.domain.telemetria.value_objects import PotenciaActiva, PotenciaReactiva


def _mf(p, q):
    return MedicionFase(
        potencia_activa=PotenciaActiva(vatios=float(p)),
        potencia_reactiva=PotenciaReactiva(var=float(q)),
    )


def test_identidad_no_cambia():
    r, s, t = _mf(1, 0), _mf(2, 0), _mf(3, 0)
    fr, fs, ft = aplicar_configuracion_ti(r, s, t, invertido=False, orden_fases=None)
    assert fr.potencia_activa.vatios == 1
    assert fs.potencia_activa.vatios == 2
    assert ft.potencia_activa.vatios == 3


def test_invertido_invierte_signo_pq():
    r, s, t = _mf(10, 5), _mf(20, 2), _mf(30, 3)
    fr, _fs, _ft = aplicar_configuracion_ti(r, s, t, invertido=True, orden_fases=None)
    assert fr.potencia_activa.vatios == -10
    assert fr.potencia_reactiva.var == -5


def test_reordenacion_permute_y_rota():
    # entradas: R=1, S=2, T=3; orden_fases = ['S','T','R'] -> expect transformed values
    r, s, t = _mf(1, 0), _mf(2, 0), _mf(3, 0)
    fr, fs, ft = aplicar_configuracion_ti(r, s, t, invertido=False, orden_fases=["S", "T", "R"])

    # Expected (manual): fr comes from entrada T (3) rotated by -240deg (== +120deg)
    # cos(120) = -0.5 -> p' = 3 * -0.5 = -1.5
    assert math.isclose(fr.potencia_activa.vatios, -1.5, rel_tol=1e-6)

    # fs comes from entrada R (1) rotated by +120deg -> p' = 1 * -0.5 = -0.5
    assert math.isclose(fs.potencia_activa.vatios, -0.5, rel_tol=1e-6)

    # ft comes from entrada S (2) rotated by +120deg -> p' = 2 * -0.5 = -1.0
    assert math.isclose(ft.potencia_activa.vatios, -1.0, rel_tol=1e-6)


def test_reordenacion_mas_inversion_aplica_ambas():
    r, s, t = _mf(1, 0), _mf(2, 0), _mf(3, 0)
    fr, fs, ft = aplicar_configuracion_ti(r, s, t, invertido=True, orden_fases=["S", "T", "R"])
    assert math.isclose(fr.potencia_activa.vatios, 1.5, rel_tol=1e-6)
    assert math.isclose(fs.potencia_activa.vatios, 0.5, rel_tol=1e-6)
    assert math.isclose(ft.potencia_activa.vatios, 1.0, rel_tol=1e-6)


def test_parse_timestamp_segundos_y_milisegundos():
    """Valida que timestamps en segundos o milisegundos se parseen al mismo datetime UTC exacto."""
    ts_segundos = 1700000000
    ts_milisegundos = 1700000000000

    dt_s = parse_timestamp(ts_segundos)
    dt_ms = parse_timestamp(ts_milisegundos)

    esperado = datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)
    assert dt_s == esperado
    assert dt_ms == esperado


def test_parse_timestamp_milisegundos_float():
    ts_ms_float = 1700000000500.0
    dt = parse_timestamp(ts_ms_float)
    assert dt == datetime(2023, 11, 14, 22, 13, 20, 500000, tzinfo=timezone.utc)


def test_parse_timestamp_iso_y_fallback():
    dt_iso = parse_timestamp("2023-11-14T22:13:20Z")
    assert dt_iso == datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)

    antes = datetime.now(timezone.utc)
    dt_invalido = parse_timestamp("fecha-invalida")
    despues = datetime.now(timezone.utc)
    assert antes <= dt_invalido <= despues


def test_rotar_fase_fasorial_coherencia_sin_distorsion():
    from src.application.mappers.fase_parser import rotar_fase_fasorial
    from src.domain.telemetria.value_objects import PotenciaAparente

    # Fase lineal pura con P=1000W, Q=0VAR -> S=1000VA, FP=1.0
    fase = MedicionFase(
        potencia_activa=PotenciaActiva(vatios=1000.0),
        potencia_reactiva=PotenciaReactiva(var=0.0),
        potencia_aparente=PotenciaAparente(va=1000.0),
    )

    # Rotar 90°: P'=0, Q'=-1000, S'=1000, FP'=0.0
    rot90 = rotar_fase_fasorial(fase, 90.0)
    assert rot90.potencia_activa is not None
    assert math.isclose(rot90.potencia_activa.vatios, 0.0, abs_tol=1e-5)
    assert rot90.potencia_reactiva is not None
    assert math.isclose(rot90.potencia_reactiva.var, -1000.0, rel_tol=1e-5)
    assert rot90.potencia_aparente is not None
    assert math.isclose(rot90.potencia_aparente.va, 1000.0, rel_tol=1e-5)
    assert rot90.factor_potencia is not None
    assert math.isclose(rot90.factor_potencia.valor, 0.0, abs_tol=1e-5)

    # Rotar 180°: P'=-1000, Q'=0, S'=1000, FP'=-1.0
    rot180 = rotar_fase_fasorial(fase, 180.0)
    assert rot180.potencia_activa is not None
    assert math.isclose(rot180.potencia_activa.vatios, -1000.0, rel_tol=1e-5)
    assert rot180.potencia_aparente is not None
    assert math.isclose(rot180.potencia_aparente.va, 1000.0, rel_tol=1e-5)
    assert rot180.factor_potencia is not None
    assert math.isclose(rot180.factor_potencia.valor, -1.0, rel_tol=1e-5)


def test_rotar_fase_fasorial_preserva_componente_distorsion_armonica_ieee1459():
    from src.application.mappers.fase_parser import rotar_fase_fasorial
    from src.domain.telemetria.value_objects import PotenciaAparente

    # Fase con distorsión: P=3000W, Q=4000VAR (S_fund = 5000VA), S_medida = 6000VA
    fase = MedicionFase(
        potencia_activa=PotenciaActiva(vatios=3000.0),
        potencia_reactiva=PotenciaReactiva(var=4000.0),
        potencia_aparente=PotenciaAparente(va=6000.0),
    )

    # Rotar 90°: las componentes fundamentales rotan, pero la distorsión D se preserva ortogonal
    rotada = rotar_fase_fasorial(fase, 90.0)
    assert rotada.potencia_aparente is not None
    # S' debe mantenerse en 6000 VA (S_fund'^2 + D^2 = 5000^2 + (6000^2 - 5000^2) = 6000^2)
    assert math.isclose(rotada.potencia_aparente.va, 6000.0, rel_tol=1e-5)
    assert rotada.factor_potencia is not None
    # FP' = P' / S' = (3000*cos(90) + 4000*sin(90)) / 6000 = 4000 / 6000 = 0.6666...
    assert math.isclose(rotada.factor_potencia.valor, 4000.0 / 6000.0, rel_tol=1e-5)
