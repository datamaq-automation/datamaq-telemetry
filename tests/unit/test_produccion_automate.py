"""tests/unit/test_produccion_automate.py — Contador de producción del Automate persistido (issue #291, punto 2).

Cada flanco del canal de producción (P1 en Madygraf: bolsas) guarda el total acumulado en base. El total sigue
después de un reinicio del proceso, y un contactor nunca cuenta como producción.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import MacAddress
from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.models_automate import ProduccionAutomateModel
from src.infrastructure.sqlalchemy.repositories.produccion_automate_repository import MySQLProduccionAutomateRepository
from tests.fakes.cargas import FakeCargasRepo as CargasEnMemoria
from tests.helpers.automate import contactor_de_prueba as _contactor
from tests.helpers.automate import instante_automate as _t

MAC = "AABBCCDDEEFF"
DISPOSITIVO = "auto-uuid-1"
BASE = datetime.now(timezone.utc) - timedelta(minutes=10)


@pytest.fixture(autouse=True)
def _estado_limpio() -> None:
    IngestarAutomateUseCase.limpiar_estado()


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _repo_disp() -> MagicMock:
    repo = MagicMock()
    repo.obtener_por_uid.return_value = Dispositivo(
        id=DISPOSITIVO, device_uid=MacAddress(MAC), nombre="Automate", modelo="Automate24V4M"
    )
    repo.guardar.side_effect = lambda d: d
    return repo


def _caso(db: Session, **kwargs) -> IngestarAutomateUseCase:
    return IngestarAutomateUseCase(
        repo_dispositivos=_repo_disp(),
        repo_produccion=MySQLProduccionAutomateRepository(db),
        desvio_maximo_s=1e9,
        **kwargs,
    )


def _pulsos(caso: IngestarAutomateUseCase, desde: int, cantidad: int) -> None:
    """Un flanco por pulso: nivel bajo, luego alto, cada segundo."""
    for i in range(desde, desde + cantidad):
        caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 1, "t": _t(base=BASE + timedelta(seconds=2 * i)), "v": 0})
        caso.ejecutar(
            f"auto24v4m/{MAC}/inst/io/v1", {"id": 1, "t": _t(base=BASE + timedelta(seconds=2 * i + 1)), "v": 1}
        )


def test_cada_flanco_guarda_el_acumulado_en_base(db: Session) -> None:
    _pulsos(_caso(db), 0, 3)

    filas = db.query(ProduccionAutomateModel).order_by(ProduccionAutomateModel.t_utc).all()
    assert [f.acumulado for f in filas] == [1, 2, 3]
    assert all(f.canal == 1 and f.device_id == DISPOSITIVO for f in filas)


def test_el_conteo_sigue_despues_de_un_reinicio(db: Session) -> None:
    _pulsos(_caso(db), 0, 3)

    IngestarAutomateUseCase.limpiar_estado()  # el proceso se reinicia: se pierde la memoria
    _pulsos(_caso(db), 3, 2)

    assert db.query(ProduccionAutomateModel).count() == 5
    ultimo = db.query(ProduccionAutomateModel).order_by(ProduccionAutomateModel.t_utc.desc()).first()
    assert ultimo.acumulado == 5


def test_un_contactor_no_suma_a_la_produccion(db: Session) -> None:
    caso = _caso(db, repo_cargas=CargasEnMemoria(_contactor(3)))
    for i, nivel in enumerate([0, 1, 0, 1]):
        caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": _t(base=BASE + timedelta(seconds=i)), "v": nivel})

    assert db.query(ProduccionAutomateModel).count() == 0


def test_el_acumulado_guardado_queda_con_su_hora_confiable(db: Session) -> None:
    caso = _caso(db, zona_automate="America/Argentina/Buenos_Aires")
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 1, "t": "2026-11-22 10:00:00", "v": 0})
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 1, "t": "2026-11-22 10:00:02", "v": 1})

    fila = db.query(ProduccionAutomateModel).one()
    assert fila.hora_confiable is False
    assert fila.t_utc == datetime(2026, 11, 22, 13, 0, 2, tzinfo=timezone.utc)


def test_repositorio_devuelve_el_ultimo_acumulado(db: Session) -> None:
    repo = MySQLProduccionAutomateRepository(db)
    assert repo.ultimo_acumulado(DISPOSITIVO, 1) is None
    _pulsos(_caso(db), 0, 4)
    assert repo.ultimo_acumulado(DISPOSITIVO, 1) == 4
