"""tests/unit/test_repositorio_configuracion_cache.py — Caché TTL de calibración TI para ingesta MQTT (#243)."""

import threading
from unittest.mock import MagicMock

from src.application.services.repositorio_configuracion_dispositivo import (
    ConfiguracionCalibracionDispositivo,
    RepositorioConfiguracionDispositivo,
)
from tests.helpers.esquema import crear_esquema

MAC = "D4:8C:49:00:53:03"
CONFIG = ConfiguracionCalibracionDispositivo(orden_fases="S-R-T", invertido=True, polaridad_ti={"R": False})


def test_acierto_de_cache_no_vuelve_a_cargar():
    cargador = MagicMock(return_value=CONFIG)
    repo = RepositorioConfiguracionDispositivo(cargador, ttl_segundos=60)

    for _ in range(50):
        assert repo.obtener_configuracion(MAC) == CONFIG

    assert cargador.call_count == 1


def test_expiracion_ttl_recarga(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr("src.application.services.repositorio_configuracion_dispositivo.time.monotonic", lambda: t[0])
    cargador = MagicMock(return_value=CONFIG)
    repo = RepositorioConfiguracionDispositivo(cargador, ttl_segundos=60)

    repo.obtener_configuracion(MAC)
    t[0] += 59
    repo.obtener_configuracion(MAC)
    assert cargador.call_count == 1
    t[0] += 2
    repo.obtener_configuracion(MAC)
    assert cargador.call_count == 2


def test_rafaga_concurrente_carga_una_sola_vez():
    cargador = MagicMock(return_value=CONFIG)
    repo = RepositorioConfiguracionDispositivo(cargador, ttl_segundos=60)
    resultados = []

    def worker():
        resultados.append(repo.obtener_configuracion(MAC))

    hilos = [threading.Thread(target=worker) for _ in range(40)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert cargador.call_count == 1
    assert all(r == CONFIG for r in resultados)


def test_fallback_neutro_si_medidor_sin_calibracion():
    repo = RepositorioConfiguracionDispositivo(lambda *_: None)
    cfg = repo.obtener_configuracion(MAC)
    assert cfg == ConfiguracionCalibracionDispositivo()
    assert cfg.invertido is False and cfg.orden_fases is None


def test_fallback_neutro_si_cargador_falla_y_no_martilla():
    cargador = MagicMock(side_effect=RuntimeError("db caida"))
    repo = RepositorioConfiguracionDispositivo(cargador, ttl_segundos=60)
    assert repo.obtener_configuracion(MAC) == ConfiguracionCalibracionDispositivo()
    repo.obtener_configuracion(MAC)
    assert cargador.call_count == 1


def test_medidores_distintos_de_una_misma_mac_no_se_pisan():
    cargador = MagicMock(side_effect=lambda mac, mid: ConfiguracionCalibracionDispositivo(invertido=bool(mid)))
    repo = RepositorioConfiguracionDispositivo(cargador)
    assert repo.obtener_configuracion(MAC, 0).invertido is False
    assert repo.obtener_configuracion(MAC, 1).invertido is True


def test_invalidar_y_fijar():
    cargador = MagicMock(return_value=ConfiguracionCalibracionDispositivo())
    repo = RepositorioConfiguracionDispositivo(cargador)
    repo.fijar_configuracion(MAC, CONFIG)
    assert repo.obtener_configuracion(MAC) == CONFIG
    assert cargador.call_count == 0
    repo.invalidar(MAC)
    repo.obtener_configuracion(MAC)
    assert cargador.call_count == 1
    repo.limpiar_cache()
    repo.obtener_configuracion(MAC)
    assert cargador.call_count == 2


def test_cargador_sql_lee_columnas_y_normaliza_mac():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from src.infrastructure.sqlalchemy.models import DeviceModel
    from src.infrastructure.sqlalchemy.repositories.configuracion_dispositivo_loader import crear_cargador_sql

    engine = create_engine("sqlite:///:memory:")
    crear_esquema(engine)
    with Session(engine) as s:
        s.add(DeviceModel(id="d1", device_uid=MAC, orden_fases="S-R-T", invertido=True, polaridad_ti={"R": False}))
        s.commit()

    cargar = crear_cargador_sql(lambda: Session(engine))
    cfg = cargar("D48C49005303", 0)
    assert cfg is not None and cfg.orden_fases == "S-R-T" and cfg.invertido is True
    assert cargar("FFFFFFFFFFFF", 0) is None


def test_parser_aplica_calibracion_de_cache_y_conserva_neutro():
    from datetime import datetime, timezone

    from src.application.mappers.payload_telemetria_parser import TelemetriaPayloadParser
    from src.domain.telemetria.entities import Dispositivo
    from src.domain.telemetria.value_objects import MacAddress

    disp = Dispositivo(id="d", device_uid=MacAddress(MAC), nombre="x")
    payload = {
        "f": [
            {"p": 100.0, "v": 220.0, "i": 1.0},
            {"p": 200.0, "v": 220.0, "i": 1.0},
            {"p": 300.0, "v": 220.0, "i": 1.0},
        ]
    }
    ahora = datetime.now(timezone.utc)
    neutro = TelemetriaPayloadParser.parsear_instantanea(
        payload, disp, ahora, config=ConfiguracionCalibracionDispositivo()
    )
    base = TelemetriaPayloadParser.parsear_instantanea(payload, disp, ahora)
    assert neutro.fase_r == base.fase_r and neutro.fase_s == base.fase_s
