"""tests/unit/test_supresor_rafagas_alertas.py — Cooldown y detección por flanco de logs de alertas de calidad (#87)."""

from datetime import datetime, timedelta, timezone

from src.domain.telemetria.servicios.supresor_rafagas_alertas import SupresorRafagasAlertasService
from src.domain.telemetria.value_objects import SeveridadAlerta

T0 = datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)


def test_primera_ocurrencia_se_emite():
    s = SupresorRafagasAlertasService()
    assert s.debe_emitir("d1", "BAJO_FACTOR_POTENCIA", SeveridadAlerta.WARNING, T0) is True


def test_repeticion_identica_dentro_de_la_ventana_se_silencia():
    s = SupresorRafagasAlertasService()
    s.debe_emitir("d1", "BAJO_FACTOR_POTENCIA", SeveridadAlerta.WARNING, T0)
    for minutos in (15, 30, 45, 59):
        assert (
            s.debe_emitir("d1", "BAJO_FACTOR_POTENCIA", SeveridadAlerta.WARNING, T0 + timedelta(minutes=minutos))
            is False
        )


def test_pasada_la_ventana_de_una_hora_se_vuelve_a_emitir():
    s = SupresorRafagasAlertasService()
    s.debe_emitir("d1", "DESBALANCE_TENSION", SeveridadAlerta.WARNING, T0)
    assert s.debe_emitir("d1", "DESBALANCE_TENSION", SeveridadAlerta.WARNING, T0 + timedelta(hours=1)) is True


def test_agravamiento_de_severidad_emite_aun_dentro_de_la_ventana():
    s = SupresorRafagasAlertasService()
    s.debe_emitir("d1", "BAJO_FACTOR_POTENCIA", SeveridadAlerta.WARNING, T0)
    assert s.debe_emitir("d1", "BAJO_FACTOR_POTENCIA", SeveridadAlerta.CRITICAL, T0 + timedelta(minutes=15)) is True
    # y la repetición del nuevo nivel vuelve a silenciarse
    assert s.debe_emitir("d1", "BAJO_FACTOR_POTENCIA", SeveridadAlerta.CRITICAL, T0 + timedelta(minutes=30)) is False


def test_atenuacion_de_severidad_no_emite_dentro_de_la_ventana():
    s = SupresorRafagasAlertasService()
    s.debe_emitir("d1", "BAJO_FACTOR_POTENCIA", SeveridadAlerta.CRITICAL, T0)
    assert s.debe_emitir("d1", "BAJO_FACTOR_POTENCIA", SeveridadAlerta.WARNING, T0 + timedelta(minutes=15)) is False


def test_claves_independientes_por_dispositivo_y_tipo():
    s = SupresorRafagasAlertasService()
    s.debe_emitir("d1", "BAJO_FACTOR_POTENCIA", SeveridadAlerta.WARNING, T0)
    assert s.debe_emitir("d2", "BAJO_FACTOR_POTENCIA", SeveridadAlerta.WARNING, T0) is True
    assert s.debe_emitir("d1", "DESBALANCE_TENSION", SeveridadAlerta.WARNING, T0) is True


def test_limpiar_vacia_el_estado():
    s = SupresorRafagasAlertasService()
    s.debe_emitir("d1", "X", SeveridadAlerta.WARNING, T0)
    s.limpiar()
    assert s.debe_emitir("d1", "X", SeveridadAlerta.WARNING, T0 + timedelta(minutes=1)) is True
