"""tests/unit/test_conectividad_automate_cableada.py — Keep-alive (#537) y transiciones de conectividad (#538).

Usa el listener y el monitor reales sobre SQLite, para cubrir el cableado y no solo los casos de uso.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.infrastructure.fastapi import vigilancia_conectividad
from src.infrastructure.paho_mqtt.mqtt_listener import MQTTListener
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.models import DeviceModel
from src.infrastructure.sqlalchemy.models_automate import TransicionConectividadAutomateModel
from tests.helpers.esquema import crear_esquema

MAC = "AABBCCDDEE02"
HACE_UNA_HORA = timedelta(hours=1)


@pytest.fixture(autouse=True)
def _estado_limpio() -> None:
    IngestarAutomateUseCase.limpiar_estado()


@pytest.fixture()
def sesiones():
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    return sessionmaker(bind=engine)


def _settings(**cambios):
    return get_settings().model_copy(update={"TOPOLOGIA_BACKEND": "db", **cambios})


def _listener(sesiones, **cambios) -> MQTTListener:
    listener = MQTTListener.__new__(MQTTListener)
    listener.settings = _settings(**cambios)
    listener.session_factory = sesiones
    listener.publicador = None
    listener._dedup = MagicMock(es_duplicado=MagicMock(return_value=False))
    listener._consumo = MagicMock()
    listener._executor = SimpleNamespace(submit=lambda funcion, *args: funcion(*args))
    return listener


def _publicar(listener: MQTTListener, sub: str, payload, retain: bool = False) -> None:
    cuerpo = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    listener._on_message(None, None, SimpleNamespace(topic=f"auto24v4m/{MAC}/{sub}", payload=cuerpo, retain=retain))


def _crear_automate(sesiones, estado: str = "ONLINE") -> None:
    with sesiones() as db:
        db.add(
            DeviceModel(
                id=str(uuid.uuid4()),
                device_uid=MAC,
                name="Automate",
                model="Automate24V4M",
                estado=estado,
                last_seen_at=datetime.now(timezone.utc) - HACE_UNA_HORA,
            )
        )
        db.commit()


def _equipo(sesiones) -> tuple[str, bool]:
    """Estado del equipo y si se lo vio en el último minuto."""
    with sesiones() as db:
        equipo = db.query(DeviceModel).one()
        visto = equipo.last_seen_at.replace(tzinfo=timezone.utc)
        return equipo.estado, datetime.now(timezone.utc) - visto < timedelta(minutes=1)


def _transiciones(sesiones) -> list[tuple[str, str]]:
    with sesiones() as db:
        filas = db.query(TransicionConectividadAutomateModel).order_by(TransicionConectividadAutomateModel.t_utc)
        return [(f.estado, f.origen) for f in filas]


def _vigilar(sesiones, monkeypatch, **cambios) -> None:
    monkeypatch.setattr(vigilancia_conectividad, "get_session_factory", lambda: sesiones)
    vigilancia_conectividad.vigilar_conectividad_una_vez(_settings(**cambios))


def test_el_keep_alive_en_texto_plano_actualiza_el_ultimo_visto(sesiones):
    _crear_automate(sesiones, estado="OFFLINE")

    _publicar(_listener(sesiones), "ka", b"alive")

    assert _equipo(sesiones) == ("ONLINE", True)
    assert _transiciones(sesiones) == [("ONLINE", "heartbeat")]


def test_el_keep_alive_no_auto_registra_equipos(sesiones):
    _publicar(_listener(sesiones), "ka", b"alive")

    with sesiones() as db:
        assert db.query(DeviceModel).count() == 0


def test_un_keep_alive_retenido_por_el_broker_no_cuenta_como_presencia(sesiones):
    _crear_automate(sesiones)

    _publicar(_listener(sesiones), "ka", b"alive", retain=True)

    assert _equipo(sesiones) == ("ONLINE", False)
    assert _transiciones(sesiones) == []


def test_la_replica_de_solo_lectura_no_escribe_con_el_keep_alive(sesiones, monkeypatch):
    _crear_automate(sesiones)

    _publicar(_listener(sesiones, INGESTA_PERSISTENCIA_HABILITADA=False), "ka", b"alive")
    _vigilar(sesiones, monkeypatch, INGESTA_PERSISTENCIA_HABILITADA=False)

    assert _transiciones(sesiones) == []


def test_corte_y_vuelta_quedan_registrados_una_sola_vez(sesiones, monkeypatch):
    _crear_automate(sesiones)
    listener = _listener(sesiones)

    _vigilar(sesiones, monkeypatch)
    _publicar(listener, "status/v1", {"rssi": -60})
    _publicar(listener, "status/v1", {"rssi": -61})

    assert _transiciones(sesiones) == [("OFFLINE", "timeout"), ("ONLINE", "heartbeat")]


def test_el_anuncio_de_encendido_no_registra_desconexion(sesiones):
    _crear_automate(sesiones)

    _publicar(_listener(sesiones), "onoff/v1", {"device_info": {"id": MAC}, "power_on": "x", "power_off": "y"})

    assert _transiciones(sesiones) == [("ONLINE", "heartbeat")]
    assert _equipo(sesiones) == ("ONLINE", True)


@pytest.mark.parametrize("aviso", [{"onoff": 0}, {"estado": "offline"}, {"status": "OFFLINE"}, {"v": 0}])
def test_un_aviso_de_desconexion_registra_offline_sin_contar_como_presencia(sesiones, aviso):
    _crear_automate(sesiones)

    _publicar(_listener(sesiones), "onoff/v1", aviso)

    assert _transiciones(sesiones) == [("OFFLINE", "lwt")]
    assert _equipo(sesiones) == ("OFFLINE", False)
