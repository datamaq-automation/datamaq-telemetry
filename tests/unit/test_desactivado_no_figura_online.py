"""tests/unit/test_desactivado_no_figura_online.py — Un equipo desactivado nunca figura ONLINE (#552).

Se usa el repositorio real sobre SQLite: la regla tiene que valer sobre `is_active` de la fila, no sobre la copia
del dispositivo que la ingesta guarda en memoria.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.application.use_cases.ingesta.conectividad_automate import registrar_latido_automate
from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.application.use_cases.ingesta.resolvedor_dispositivo import ResolvedorDispositivoIngesta
from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.application.use_cases.monitorear_salud_dispositivos import MonitorearSaludDispositivosUseCase
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress, ReglaAlertaConectividad
from src.infrastructure.sqlalchemy.models import DeviceModel
from src.infrastructure.sqlalchemy.repositories.dispositivos_repository import MySQLDispositivosRepository
from tests.fakes.telemetria import FakeTelemetriaRepo
from tests.helpers.esquema import crear_esquema

MAC = "D48C49005301"
HACE_UNA_HORA = datetime.now(timezone.utc) - timedelta(hours=1)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    ResolvedorDispositivoIngesta.limpiar_cache()
    IngestarAutomateUseCase.limpiar_estado()
    with sessionmaker(bind=engine)() as sesion:
        yield sesion
    ResolvedorDispositivoIngesta.limpiar_cache()
    IngestarAutomateUseCase.limpiar_estado()


def _alta(db: Session, activo: bool, estado: str = "OFFLINE", visto: datetime | None = HACE_UNA_HORA) -> None:
    db.add(DeviceModel(id="dev-1", device_uid=MAC, name="PM", esta_activo=activo, estado=estado, last_seen_at=visto))
    db.commit()


def _fila(db: Session) -> DeviceModel:
    db.expire_all()
    return db.query(DeviceModel).filter(DeviceModel.id == "dev-1").one()


def _activar(db: Session, activo: bool) -> None:
    """Cambio de vigencia por fuera de la ingesta (API de otro proceso o SQL directo): no invalida cachés."""
    _fila(db).esta_activo = activo
    db.commit()


def _inst(repo: MySQLDispositivosRepository, momento: datetime) -> None:
    ingesta = IngestarTelemetriaUseCase(repo_dispositivos=repo, repo_telemetria=FakeTelemetriaRepo())
    payload = {"timestamp": momento.isoformat(), "phase_r": {"v": 220.0, "i": 10.0, "p": 2200.0, "pf": 0.98}}
    ingesta.ejecutar(f"m/wifi/{MAC}/inst", payload, hora_recepcion=momento)


@pytest.mark.parametrize("en_cache", [False, True])
def test_la_telemetria_de_un_desactivado_no_lo_pone_online(db, en_cache):
    _alta(db, activo=en_cache)
    repo = MySQLDispositivosRepository(db)
    if en_cache:
        _inst(repo, HACE_UNA_HORA)
        _activar(db, False)

    _inst(repo, HACE_UNA_HORA + timedelta(minutes=5))

    assert _fila(db).estado == "OFFLINE"


def test_el_automate_desactivado_con_la_cache_vieja_no_figura_online(db):
    _alta(db, activo=True)
    repo = MySQLDispositivosRepository(db)
    IngestarAutomateUseCase(repo_dispositivos=repo).ejecutar(f"auto24v4m/{MAC}/status", {})
    assert _fila(db).estado == "ONLINE"
    _activar(db, False)

    IngestarAutomateUseCase(repo_dispositivos=repo).ejecutar(f"auto24v4m/{MAC}/status", {})

    assert _fila(db).estado == "OFFLINE"


def test_el_keep_alive_de_un_automate_desactivado_no_lo_pone_online(db):
    _alta(db, activo=False)

    registrar_latido_automate(MySQLDispositivosRepository(db), None, f"auto24v4m/{MAC}/ka", datetime.now(timezone.utc))

    assert _fila(db).estado == "OFFLINE"


def test_desactivar_un_equipo_online_lo_deja_offline(db):
    _alta(db, activo=True, estado="ONLINE")
    repo = MySQLDispositivosRepository(db)
    dispositivo = repo.obtener_por_id("dev-1")
    assert dispositivo is not None
    dispositivo.esta_activo = False

    guardado = repo.guardar(dispositivo)

    assert guardado.estado == EstadoDispositivo.OFFLINE


def test_el_alta_de_un_equipo_inactivo_no_nace_online(db):
    nuevo = Dispositivo(
        id="dev-2",
        device_uid=MacAddress("AABBCCDDEEFF"),
        nombre="PM",
        esta_activo=False,
        estado=EstadoDispositivo.ONLINE,
    )

    assert MySQLDispositivosRepository(db).guardar(nuevo).estado == EstadoDispositivo.OFFLINE


@pytest.mark.parametrize("visto", [HACE_UNA_HORA, None])
def test_el_monitor_corrige_un_desactivado_que_quedo_online_sin_abrir_alerta(db, visto):
    _alta(db, activo=False, estado="ONLINE", visto=visto)
    antes = _fila(db).last_seen_at
    telemetria = FakeTelemetriaRepo()
    monitor = MonitorearSaludDispositivosUseCase(
        MySQLDispositivosRepository(db), telemetria, regla=ReglaAlertaConectividad(timeout_segundos=900)
    )

    assert monitor.ejecutar() == []

    assert _fila(db).estado == "OFFLINE"
    assert _fila(db).last_seen_at == antes
    assert telemetria.listar_alertas() == []


def test_al_reactivarlo_vuelve_a_online_con_el_siguiente_mensaje(db):
    _alta(db, activo=False)
    repo = MySQLDispositivosRepository(db)
    IngestarAutomateUseCase(repo_dispositivos=repo).ejecutar(f"auto24v4m/{MAC}/status", {})
    _activar(db, True)

    IngestarAutomateUseCase(repo_dispositivos=repo).ejecutar(f"auto24v4m/{MAC}/status", {})

    assert _fila(db).estado == "ONLINE"
