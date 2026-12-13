"""tests/unit/test_automate_desactivado_descarta.py — Automate desactivado descarta toda ingesta (#557)."""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.application.use_cases.ingesta.conectividad_automate import registrar_latido_automate
from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.application.use_cases.ingesta.resolvedor_dispositivo import ResolvedorDispositivoIngesta
from src.infrastructure.sqlalchemy.models import DeviceModel
from src.infrastructure.sqlalchemy.repositories.dispositivos_repository import MySQLDispositivosRepository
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


def _alta_automate(db: Session, *, activo: bool, estado: str = "OFFLINE") -> None:
    db.add(
        DeviceModel(
            id="auto-1",
            device_uid=MAC,
            name="Automate-3564",
            model="Automate24V4M",
            esta_activo=activo,
            estado=estado,
            last_seen_at=HACE_UNA_HORA,
        )
    )
    db.commit()


def _fila(db: Session) -> DeviceModel:
    db.expire_all()
    fila = db.query(DeviceModel).filter_by(id="auto-1").one()
    return fila


def _repos_mock():
    repo_cargas = MagicMock()
    repo_cargas.listar_por_dispositivo.return_value = [
        MagicMock(id="carga-1", dispositivo_id="auto-1", nombre="Prensa", canal=1, nivel_activo=1)
    ]
    return {
        "repo_cargas": repo_cargas,
        "repo_estados": MagicMock(),
        "repo_produccion": MagicMock(),
        "repo_transiciones": MagicMock(),
        "repo_lecturas": MagicMock(),
        "logger": MagicMock(),
    }


def test_automate_desactivado_descarta_data_up_sin_persistir_ni_ponerse_online(db: Session):
    """Un Automate con esta_activo=False descarta data/up, no persiste lecturas/estados/producción/transiciones y queda OFFLINE."""
    _alta_automate(db, activo=False)
    mocks = _repos_mock()
    caso = IngestarAutomateUseCase(repo_dispositivos=MySQLDispositivosRepository(db), **mocks)

    ahora_iso = datetime.now(timezone.utc).isoformat()
    payload = {"t": ahora_iso, "v": {"1": 1, "cont_total": 42}}
    caso.ejecutar(f"auto24v4m/{MAC}/data/up", payload)
    caso.ejecutar(f"auto24v4m/{MAC}/data/up", payload)

    mocks["repo_lecturas"].guardar.assert_not_called()
    mocks["repo_estados"].guardar.assert_not_called()
    mocks["repo_produccion"].guardar.assert_not_called()
    mocks["repo_transiciones"].guardar.assert_not_called()
    assert _fila(db).estado == "OFFLINE"
    assert _fila(db).last_seen_at == HACE_UNA_HORA
    # Log acotado: se emite una sola vez en la ventana aunque lleguen 2 mensajes
    assert mocks["logger"].warning.call_count == 1
    assert mocks["logger"].warning.call_args[0][0] == "automate_descartado_inactivo"


def test_automate_desactivado_descarta_inst_io_y_onoff_sin_persistir(db: Session):
    """Un Automate desactivado descarta inst/io, rt/io y onoff (conexión/LWT) sin guardar estados ni transiciones."""
    _alta_automate(db, activo=False)
    mocks = _repos_mock()
    caso = IngestarAutomateUseCase(repo_dispositivos=MySQLDispositivosRepository(db), **mocks)

    ahora_iso = datetime.now(timezone.utc).isoformat()
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io", {"t": ahora_iso, "in1": 1})
    caso.ejecutar(f"auto24v4m/{MAC}/rt/io", {"t": ahora_iso, "in1": 0})
    caso.ejecutar(f"auto24v4m/{MAC}/onoff", {"status": "online"})
    caso.ejecutar(f"auto24v4m/{MAC}/onoff", {"status": "offline"})

    mocks["repo_estados"].guardar.assert_not_called()
    mocks["repo_produccion"].guardar.assert_not_called()
    mocks["repo_transiciones"].guardar.assert_not_called()
    assert _fila(db).estado == "OFFLINE"
    assert _fila(db).last_seen_at == HACE_UNA_HORA


def test_automate_desactivado_descarta_keep_alive_y_no_registra_transicion(db: Session):
    """El keep-alive (/ka) de un Automate desactivado retorna False, no guarda transición ni actualiza last_seen_at."""
    _alta_automate(db, activo=False)
    repo_transiciones = MagicMock()
    logger = MagicMock()

    ok = registrar_latido_automate(
        MySQLDispositivosRepository(db),
        repo_transiciones,
        f"auto24v4m/{MAC}/ka",
        datetime.now(timezone.utc),
        logger=logger,
    )

    assert ok is False
    repo_transiciones.guardar.assert_not_called()
    assert _fila(db).estado == "OFFLINE"
    assert _fila(db).last_seen_at == HACE_UNA_HORA
    assert logger.warning.call_count == 1
    assert logger.warning.call_args[0][0] == "automate_descartado_inactivo"


def test_automate_desactivado_tras_invalidar_cache_deja_de_persistir(db: Session):
    """Si un Automate estaba activo y en caché, al desactivarlo e invalidar su caché descarta los mensajes siguientes."""
    _alta_automate(db, activo=True, estado="ONLINE")
    mocks = _repos_mock()
    repo_disp = MySQLDispositivosRepository(db)
    caso = IngestarAutomateUseCase(repo_dispositivos=repo_disp, **mocks)

    caso.ejecutar(f"auto24v4m/{MAC}/status", {})
    assert mocks["repo_transiciones"].guardar.call_count == 1

    # Desactivación (como hace GestionarDispositivosUseCase)
    disp = repo_disp.obtener_por_id("auto-1")
    assert disp is not None
    disp.esta_activo = False
    repo_disp.guardar(disp)
    IngestarAutomateUseCase.invalidar_equipo(MAC)

    mocks["repo_transiciones"].reset_mock()
    ahora_iso = datetime.now(timezone.utc).isoformat()
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io", {"t": ahora_iso, "in1": 1})

    mocks["repo_estados"].guardar.assert_not_called()
    mocks["repo_transiciones"].guardar.assert_not_called()
    assert _fila(db).estado == "OFFLINE"
