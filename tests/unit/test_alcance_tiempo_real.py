"""tests/unit/test_alcance_tiempo_real.py — A qué medidores renovar el modo de tiempo real (#15, #92)."""

from datetime import datetime, timedelta, timezone

from src.domain.telemetria.servicios.alcance_tiempo_real import (
    VENTANA_RECEPCION_RECIENTE_S,
    AlcanceTiempoReal,
    alcance_de_clientes,
    alcance_de_suscripciones,
    publico_recientemente,
)
from src.domain.telemetria.servicios.limitador_rafaga import (
    LimitadorRafagaService,
)

AHORA = datetime(2026, 10, 11, 21, 0, tzinfo=timezone.utc)


# --- Dominio: alcance por suscripción (#92) ---


def test_alcance_sin_clientes_es_vacio():
    assert alcance_de_clientes([]).vacio
    assert alcance_de_suscripciones([]).vacio


def test_alcance_solo_suscripto():
    """Con suscripción a A, el alcance contiene A y no B (specs/rafaga-por-cliente-y-tope.md §6)."""
    alcance = alcance_de_suscripciones([["ECC9FF005306"]])
    assert "ECC9FF005306" in alcance.dispositivos
    assert "D48C49005304" not in alcance.dispositivos
    assert not alcance.vacio


def test_union_de_suscripciones_sin_duplicar():
    """Dos clientes sobre A dan un solo A en el alcance (specs/rafaga-por-cliente-y-tope.md §6)."""
    alcance = alcance_de_suscripciones([["ECC9FF005306"], ["ECC9FF005306"]])
    assert alcance.dispositivos == frozenset({"ECC9FF005306"})


def test_cliente_sin_suscripcion_no_aporta_alcance_corte_defensivo_d1():
    """Bajo D1 (corte duro defensivo), conexiones sin suscripción explícita no renuevan ráfagas."""

    class DummyClient:
        def __init__(self) -> None:
            self.suscripciones: set[str] = set()

    assert alcance_de_clientes([DummyClient()]).vacio


def test_cubre():
    solo_a = AlcanceTiempoReal(dispositivos=frozenset({"ECC9FF005306"}))
    a_y_b = AlcanceTiempoReal(dispositivos=frozenset({"ECC9FF005306", "D48C49005304"}))
    vacio = AlcanceTiempoReal(dispositivos=frozenset())

    assert a_y_b.cubre(solo_a)
    assert not solo_a.cubre(a_y_b)
    assert not vacio.cubre(solo_a)
    assert a_y_b.cubre(vacio)
    assert vacio.cubre(vacio)


# --- Dominio: tope por minuto ventana deslizante (#92) ---


def test_tope_por_minuto_ventana_deslizante():
    """N+1 renovaciones en 60 s: solo N pasan (specs/rafaga-por-cliente-y-tope.md §6, D2: N=2)."""
    limitador = LimitadorRafagaService(ventana_segundos=60.0, max_renovaciones=2)
    uid = "ECC9FF005306"

    # t = 0 s (primera renovación: pasa)
    assert limitador.registrar_renovacion(uid, ahora_ts=0.0) is True

    # t = 30 s (segunda renovación: pasa, tope N=2 alcanzado)
    assert limitador.registrar_renovacion(uid, ahora_ts=30.0) is True

    # t = 45 s (tercera renovación: N+1 en <60s, debe ser rechazada)
    assert limitador.puede_renovar(uid, ahora_ts=45.0) is False
    assert limitador.registrar_renovacion(uid, ahora_ts=45.0) is False

    # t = 61 s (la primera a t=0 s ya salió de la ventana deslizante: pasa)
    assert limitador.puede_renovar(uid, ahora_ts=61.0) is True
    assert limitador.registrar_renovacion(uid, ahora_ts=61.0) is True

    # t = 62 s (ahora están t=30s y t=61s: tope de nuevo alcanzado)
    assert limitador.puede_renovar(uid, ahora_ts=62.0) is False


# --- Dominio: recepción reciente ---


def test_publico_recientemente_respeta_la_ventana_de_10_minutos():
    assert VENTANA_RECEPCION_RECIENTE_S == 600
    assert publico_recientemente(AHORA - timedelta(seconds=600), AHORA)
    assert not publico_recientemente(AHORA - timedelta(seconds=601), AHORA)


def test_dispositivo_que_nunca_publico_no_es_reciente():
    assert not publico_recientemente(None, AHORA)
