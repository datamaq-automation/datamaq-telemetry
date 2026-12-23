"""tests/unit/test_potencia_negativa_relativa.py — |P| tiene que ser apreciable frente a S (#329)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from src.application.use_cases.ingesta.procesador_alertas_ingesta import ProcesadorAlertasIngesta
from src.domain.telemetria.entities import AlertaDispositivo, Dispositivo, LecturaInstantanea, MedicionFase
from src.domain.telemetria.services import AnalizadorCalidadEnergiaService as Analizador
from src.domain.telemetria.value_objects import (
    Corriente,
    FactorPotencia,
    MacAddress,
    PotenciaActiva,
    PotenciaAparente,
    Tension,
)
from src.infrastructure.paho_mqtt import mqtt_listener
from src.infrastructure.settings.config import ConfiguracionInvalidaError, Settings

AHORA = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
UID = "AA:BB:CC:DD:EE:01"
BANCO_VA = 78_000.0


@pytest.fixture(autouse=True)
def _estado_limpio() -> Iterator[None]:
    previo = ProcesadorAlertasIngesta.fraccion_minima_s
    ProcesadorAlertasIngesta.limpiar_estado()
    yield
    ProcesadorAlertasIngesta.fraccion_minima_s = previo
    ProcesadorAlertasIngesta.limpiar_estado()


def _lectura(p_w: float, s_va: float | None, ahora: datetime = AHORA) -> LecturaInstantanea:
    """Trifásica equilibrada: cada fase lleva un tercio."""
    fase = MedicionFase(
        tension=Tension(230.0),
        corriente=Corriente((s_va or abs(p_w)) / 3 / 230),
        potencia_activa=PotenciaActiva(p_w / 3),
        potencia_aparente=None if s_va is None else PotenciaAparente(s_va / 3),
        factor_potencia=FactorPotencia(p_w / s_va) if s_va else None,
    )
    return LecturaInstantanea(
        id=None,
        dispositivo_id="dev-1",
        registrado_en=ahora,
        fase_r=fase,
        fase_s=fase,
        fase_t=fase,
        potencia_activa_total=PotenciaActiva(p_w),
        potencia_aparente_total=None if s_va is None else PotenciaAparente(s_va),
    )


def _total(p_w: float, s_va: float | None, **kwargs: float) -> AlertaDispositivo | None:
    return Analizador.evaluar_alerta_potencia_negativa("dev-1", _lectura(p_w, s_va), **kwargs)


@pytest.mark.parametrize("p_w", [-101.0, -241.0, -733.0])
def test_el_banco_de_capacitores_solo_no_es_una_alarma(p_w: float) -> None:
    """Rango medido en el transformador con falsas alarmas: de -0,13 % a -0,94 % de S."""
    assert _total(p_w, BANCO_VA) is None


@pytest.mark.parametrize("p_w", [-54_000.0, -4_100.0])
def test_un_ti_invertido_con_carga_sigue_saltando(p_w: float) -> None:
    assert _total(p_w, 60_000.0) is not None


def test_el_limite_es_el_3_por_ciento_de_s() -> None:
    assert _total(-3_000.0, 100_000.0) is None
    assert _total(-3_001.0, 100_000.0) is not None


@pytest.mark.parametrize("s_va", [None, 0.0])
def test_sin_s_se_comporta_como_antes(s_va: float | None) -> None:
    assert _total(-101.0, s_va) is not None
    assert _total(-99.0, s_va) is None


def test_el_umbral_en_w_sigue_vigente() -> None:
    assert _total(-99.0, 200.0) is None


def test_la_fraccion_se_puede_cambiar() -> None:
    assert _total(-241.0, BANCO_VA, fraccion_minima_s=0.0) is not None


def test_ti_invertido_aplica_la_misma_regla_por_fase() -> None:
    """Un banco de 100 kVA por fase con 1° de error da -1,7 kW: superaba el umbral fijo de -500 W."""
    assert Analizador.evaluar_alerta_ti_invertido("dev-1", _lectura(-5_100.0, 300_000.0)) == []
    assert len(Analizador.evaluar_alerta_ti_invertido("dev-1", _lectura(-54_000.0, 60_000.0))) == 3
    assert len(Analizador.evaluar_alerta_ti_invertido("dev-1", _lectura(-5_100.0, None))) == 3


def _ingerir(
    lectura: LecturaInstantanea, ahora: datetime, abiertas: list[AlertaDispositivo]
) -> list[AlertaDispositivo]:
    repo = MagicMock()
    repo.listar_alertas.return_value = abiertas
    ProcesadorAlertasIngesta.procesar_alertas(
        dispositivo=Dispositivo(id="dev-1", device_uid=MacAddress(UID), nombre="Equipo"),
        mac_raw=UID,
        lectura=lectura,
        recorded_at=ahora,
        repo_telemetria=repo,
        publicador=None,
        logger=None,
    )
    guardadas = [llamada.args[0] for llamada in repo.guardar_alerta.call_args_list]
    return [a for a in guardadas if a.tipo_alerta in ("POTENCIA_NEGATIVA", "TI_INVERTIDO")]


def test_la_ingesta_abre_con_carga_y_cierra_sola_con_el_banco_solo() -> None:
    abiertas: list[AlertaDispositivo] = []
    for i in range(3):
        momento = AHORA + timedelta(seconds=10 * i)
        abiertas += _ingerir(_lectura(-54_000.0, 60_000.0, momento), momento, [])
    assert {a.tipo_alerta for a in abiertas} == {"POTENCIA_NEGATIVA", "TI_INVERTIDO"}

    momento = AHORA + timedelta(minutes=5)
    cerradas = _ingerir(_lectura(-241.0, BANCO_VA, momento), momento, abiertas)

    assert {id(a) for a in cerradas} == {id(a) for a in abiertas}
    assert all(a.resuelta_en == momento for a in cerradas)


def test_la_ingesta_usa_el_valor_configurado() -> None:
    mqtt_listener._configurar_umbral_potencia_negativa(MagicMock(ALERTA_POTENCIA_NEGATIVA_MIN_PCT_S=0.1))
    abiertas: list[AlertaDispositivo] = []
    for i in range(3):
        momento = AHORA + timedelta(seconds=10 * i)
        abiertas += _ingerir(_lectura(-241.0, BANCO_VA, momento), momento, [])
    assert [a.tipo_alerta for a in abiertas][:1] == ["POTENCIA_NEGATIVA"]


def test_el_listener_configura_el_umbral_aunque_los_correos_esten_apagados(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mqtt_listener, "_configurar_energia_desde_potencia", lambda _: None)
    monkeypatch.setattr(mqtt_listener, "_configurar_cache_calibracion", lambda _: None)
    settings = Settings(APP_ENV="test", ALERTAS_EMAIL_HABILITADAS=False, ALERTA_POTENCIA_NEGATIVA_MIN_PCT_S=5)

    monkeypatch.setattr(mqtt_listener, "get_settings", lambda: settings)
    monkeypatch.setattr(mqtt_listener, "get_session_factory", MagicMock)

    mqtt_listener.MQTTListener()

    assert ProcesadorAlertasIngesta.fraccion_minima_s == 0.05


@pytest.mark.parametrize("valor", [-1, 100])
def test_un_porcentaje_sin_sentido_no_arranca(valor: float) -> None:
    with pytest.raises(ConfiguracionInvalidaError):
        Settings(APP_ENV="test", ALERTA_POTENCIA_NEGATIVA_MIN_PCT_S=valor)
