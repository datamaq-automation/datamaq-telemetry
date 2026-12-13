"""tests/unit/domain/test_dispositivo_monotonicidad.py — Monotonicidad en Dispositivo.marcar_online (#203)."""

from datetime import datetime, timedelta, timezone

from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress


def _crear_dispositivo() -> Dispositivo:
    return Dispositivo(
        id="dev-test-monotono",
        device_uid=MacAddress("8C8C29005309"),
        nombre="Smart Pro15 Cliente Gamma",
        estado=EstadoDispositivo.OFFLINE,
        visto_por_ultima_vez=None,
    )


def test_marcar_online_inicial_asigna_timestamp_y_estado():
    dev = _crear_dispositivo()
    t1 = datetime(2026, 11, 18, 6, 0, 0, tzinfo=timezone.utc)

    dev.marcar_online(t1)

    assert dev.estado == EstadoDispositivo.ONLINE
    assert dev.online is True
    assert dev.visto_por_ultima_vez == t1


def test_marcar_online_con_fecha_pasada_no_retrocede_visto_por_ultima_vez():
    dev = _crear_dispositivo()
    t_reciente = datetime(2026, 11, 18, 6, 30, 0, tzinfo=timezone.utc)
    t_pasado = datetime(2026, 11, 18, 4, 15, 0, tzinfo=timezone.utc)

    dev.marcar_online(t_reciente)
    assert dev.visto_por_ultima_vez == t_reciente

    # Llegada de paquete histórico (backfill)
    dev.marcar_online(t_pasado)

    assert dev.estado == EstadoDispositivo.ONLINE
    assert dev.online is True
    assert dev.visto_por_ultima_vez == t_reciente


def test_marcar_online_con_fecha_futura_avanza_visto_por_ultima_vez():
    dev = _crear_dispositivo()
    t1 = datetime(2026, 11, 18, 6, 0, 0, tzinfo=timezone.utc)
    t2 = t1 + timedelta(minutes=15)

    dev.marcar_online(t1)
    dev.marcar_online(t2)

    assert dev.visto_por_ultima_vez == t2
    assert dev.online is True


def test_marcar_online_sin_argumento_usa_ahora_y_respeta_monotonicidad():
    dev = _crear_dispositivo()
    t_antiguo = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    dev.marcar_online(t_antiguo)

    dev.marcar_online()

    assert dev.estado == EstadoDispositivo.ONLINE
    assert dev.online is True
    assert dev.visto_por_ultima_vez is not None
    assert dev.visto_por_ultima_vez > t_antiguo
