"""tests/unit/test_alta_madygraf_sintetica.py — Prueba sintética de punta a punta del alta (issue #291, punto 5).

Corre `scripts/provision_confeccionadora.py` sobre SQLite (nunca la base real) y después manda payloads
`inst/io/v1` en formato dict y lista, `rt/io`, `datalogger` y `onoff` al caso de uso de ingesta. Verifica que
el contador de producción, los estados y el heartbeat queden como se espera.
"""

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.domain.telemetria.entities import Organizacion
from src.domain.telemetria.value_objects import EstadoDispositivo
from src.infrastructure.sqlalchemy.models import DeviceModel, MachineModel
from src.infrastructure.sqlalchemy.models_automate import ProduccionAutomateModel
from src.infrastructure.sqlalchemy.mysql_repositories import MySQLDispositivosRepository
from src.infrastructure.sqlalchemy.repositories.estados_entrada_automate_repository import (
    MySQLEstadosEntradaAutomateRepository,
)
from src.infrastructure.sqlalchemy.repositories.produccion_automate_repository import MySQLProduccionAutomateRepository
from tests.helpers.esquema import crear_esquema

RAIZ = Path(__file__).resolve().parents[2]
AUTOMATE_ID = "112233445566"  # el ID del Automate tal como lo recibe el script (sin separadores)
SMARTPLUS_MAC = "AABBCCDDEE01"
ORG = Organizacion(id="org-madygraf", nombre="Cliente Confecciones")
PLANTA = SimpleNamespace(id="planta-madygraf", nombre="Planta Principal", organizacion_id=ORG.id)


def _cargar_script():
    spec = importlib.util.spec_from_file_location(
        "provision_confeccionadora", RAIZ / "scripts" / "provision_confeccionadora.py"
    )
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class OrganizacionesDeSinteticas:
    """Organización y planta declaradas, como en data/organizaciones.yml. Sin layout ni nodos: no los necesita el alta."""

    def listar_organizaciones(self):
        return [ORG]

    def obtener_por_id(self, organizacion_id):
        return ORG if organizacion_id == ORG.id else None

    def listar_plantas(self, organizacion_id=None):
        return [PLANTA]

    def obtener_planta_por_id(self, planta_id):
        return PLANTA if planta_id == PLANTA.id else None

    def obtener_nodos_unifilar(self, planta_id):
        return []

    def obtener_zonas_planta(self, planta_id):
        return []

    def obtener_dispositivos_layout(self, planta_id):
        return []

    def obtener_instalacion_medidor(self, dispositivo_id):
        return None

    def obtener_lineas_base_planta(self, planta_id):
        return []


@pytest.fixture(autouse=True)
def _estado_limpio() -> None:
    IngestarAutomateUseCase.limpiar_estado()


@pytest.fixture()
def fabrica_sesiones():
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    return sessionmaker(bind=engine)


@pytest.fixture()
def db(fabrica_sesiones) -> Session:
    session = fabrica_sesiones()
    try:
        yield session
    finally:
        session.close()


def _alta(fabrica_sesiones, dry_run: bool = False) -> None:
    script = _cargar_script()
    script.provisionar_planta_y_maquina(
        smartplus_mac=SMARTPLUS_MAC,
        automate_id=AUTOMATE_ID,
        dry_run=dry_run,
        session_factory=fabrica_sesiones,
        repo_orgs=OrganizacionesDeSinteticas(),
    )


def _caso(db: Session) -> IngestarAutomateUseCase:
    return IngestarAutomateUseCase(
        repo_dispositivos=MySQLDispositivosRepository(db),
        repo_produccion=MySQLProduccionAutomateRepository(db),
        repo_estados=MySQLEstadosEntradaAutomateRepository(db),
        desvio_maximo_s=1e9,
    )


def test_el_alta_crea_automate_y_maquina_en_la_base_sintetica(fabrica_sesiones, db: Session) -> None:
    _alta(fabrica_sesiones)

    automate = db.query(DeviceModel).filter(DeviceModel.device_uid == AUTOMATE_ID).one()
    assert automate.model == "Automate24V4M"
    maquina = db.query(MachineModel).filter(MachineModel.name == "Confeccionadora de Bolsas").one()
    assert float(maquina.on_threshold_w) == 100.0  # el umbral de marcha se aplica con la actualización del alta


def test_el_alta_es_idempotente(fabrica_sesiones, db: Session) -> None:
    _alta(fabrica_sesiones)
    _alta(fabrica_sesiones)

    assert db.query(DeviceModel).filter(DeviceModel.device_uid == AUTOMATE_ID).count() == 1
    assert db.query(MachineModel).filter(MachineModel.name == "Confeccionadora de Bolsas").count() == 1


def test_dry_run_no_escribe_nada(fabrica_sesiones, db: Session) -> None:
    _alta(fabrica_sesiones, dry_run=True)

    assert db.query(DeviceModel).filter(DeviceModel.device_uid == AUTOMATE_ID).count() == 0


def test_punta_a_punta_produccion_con_payload_dict_y_lista(fabrica_sesiones, db: Session) -> None:
    _alta(fabrica_sesiones)
    caso = _caso(db)
    topico = f"auto24v4m/{AUTOMATE_ID}/inst/io/v1"
    base = datetime.now(timezone.utc) - timedelta(minutes=5)

    def t(segundos: int) -> str:
        return (base + timedelta(seconds=segundos)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    # Formato dict (un puerto por mensaje): dos bolsas.
    caso.ejecutar(topico, {"id": 1, "t": t(0), "v": 0})
    caso.ejecutar(topico, {"id": 1, "t": t(1), "v": 1})
    # Formato lista (varios puertos por mensaje): una bolsa más, con otros puertos al mismo tiempo.
    caso.ejecutar(topico, [{"id": 1, "t": t(2), "v": 0}, {"id": 2, "t": t(2), "v": 0}])
    caso.ejecutar(topico, [{"id": 1, "t": t(3), "v": 1}, {"id": 2, "t": t(3), "v": 0}])
    # Nivel alto sostenido en un mensaje periódico: no suma.
    caso.ejecutar(topico, {"id": 1, "t": t(4), "v": 1})

    acumulados = [f.acumulado for f in db.query(ProduccionAutomateModel).order_by(ProduccionAutomateModel.t_utc).all()]
    assert acumulados == [1, 2]


def test_punta_a_punta_rafaga_datalogger_y_onoff(fabrica_sesiones, db: Session) -> None:
    _alta(fabrica_sesiones)
    caso = _caso(db)
    base = datetime.now(timezone.utc) - timedelta(minutes=5)

    def t(segundos: int) -> str:
        return (base + timedelta(seconds=segundos)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    caso.ejecutar(f"auto24v4m/{AUTOMATE_ID}/rt/io/v1", [{"id": 1, "t": t(0), "v": 0}, {"id": 1, "t": t(1), "v": 1}])
    # El buffer tras un corte llega desordenado: se ordena por tiempo antes de contar.
    caso.ejecutar(
        f"auto24v4m/{AUTOMATE_ID}/datalogger/v1",
        [{"id": 1, "t": t(10), "v": 0}, {"id": 1, "t": t(11), "v": 1}],
    )
    caso.ejecutar(f"auto24v4m/{AUTOMATE_ID}/onoff/v1", {"t": t(12), "estado": "online"})

    assert db.query(ProduccionAutomateModel).count() == 2
    assert db.query(ProduccionAutomateModel).order_by(ProduccionAutomateModel.t_utc.desc()).first().acumulado == 2


def test_el_heartbeat_deja_el_automate_en_linea(fabrica_sesiones, db: Session) -> None:
    _alta(fabrica_sesiones)
    caso = _caso(db)
    caso.ejecutar(f"auto24v4m/{AUTOMATE_ID}/status/v1", {"ip": "10.0.0.9", "rssi": -60})

    automate = db.query(DeviceModel).filter(DeviceModel.device_uid == AUTOMATE_ID).one()
    assert automate.estado == EstadoDispositivo.ONLINE.value
