"""tests/unit/test_muestras_fw141_automate.py — La ingesta contra muestras de fw V1.4.1 (#540, #546).

El fixture son 10 mensajes reales anonimizados: red, correo, nombres y MAC son ficticios; las fechas se
corrieron al 2026-01-01 conservando la hora y -03:00. `v` de `data/up` y `b` de `inst/block` son reales.
Ninguna muestra tiene P1 accionado, así que no prueban el conteo con la máquina produciendo.
"""

import json
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

import src.infrastructure.sqlalchemy.models  # noqa: F401  # antes de models_automate: ciclo preexistente
from src.application.use_cases.calcular_produccion_automate import CalcularProduccionAutomateUseCase
from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.domain.automate.value_objects import VariablesAutomate
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress
from src.infrastructure.sqlalchemy.models_automate import LecturaVariableAutomateModel, ProduccionAutomateModel
from src.infrastructure.sqlalchemy.repositories.lecturas_variable_automate_repository import (
    MySQLLecturasVariableAutomateRepository,
)
from src.infrastructure.sqlalchemy.repositories.produccion_automate_repository import MySQLProduccionAutomateRepository
from tests.fakes.automate import FakeEstadosEntradaAutomateRepo
from tests.fakes.cargas import FakeCargasRepo
from tests.helpers.automate import contactor_de_prueba
from tests.helpers.esquema import crear_esquema

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "automate" / "muestras_fw141.jsonl"
MAC = "AABBCCDDEE01"
DISPOSITIVO = "auto-uuid-1"
DATOS_QUE_NO_VAN_AL_LOG = ("example.com", "red-ficticia", "192.0.2.", "00:00:5E", "SN0000000000", "-ficticio", "154083")


@pytest.fixture(autouse=True)
def _estado_limpio() -> None:
    IngestarAutomateUseCase.limpiar_estado()


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _muestras() -> list[dict[str, Any]]:
    """En orden de recepción (el archivo no está ordenado)."""
    lineas = FIXTURE.read_text(encoding="utf-8").splitlines()
    return sorted((json.loads(x) for x in lineas if x.strip()), key=lambda m: m["received_at"])


def _ingerir(db: Session, logger: MagicMock, **kwargs: Any) -> tuple[Dispositivo, FakeEstadosEntradaAutomateRepo]:
    dispositivo = Dispositivo(id=DISPOSITIVO, device_uid=MacAddress(MAC), nombre="Automate", modelo="Automate24V4M")
    repo_disp = MagicMock()
    repo_disp.obtener_por_uid.return_value = dispositivo
    repo_disp.guardar.side_effect = lambda d: d
    estados = FakeEstadosEntradaAutomateRepo()
    caso = IngestarAutomateUseCase(
        repo_dispositivos=repo_disp,
        logger=logger,
        repo_estados=estados,
        repo_lecturas=MySQLLecturasVariableAutomateRepository(db),
        repo_produccion=MySQLProduccionAutomateRepository(db),
        **kwargs,
    )
    for muestra in _muestras():
        caso.ejecutar(muestra["topic"], muestra["payload"])
    return dispositivo, estados


def test_el_fixture_trae_los_cinco_topicos() -> None:
    topicos = [m["topic"].split("/", 2)[2] for m in _muestras()]
    esperado = {"data/up/v1": 3, "inst/block/v1": 2, "inst/io/v1": 1, "onoff/v1": 2, "status/v1": 2}
    assert {t: topicos.count(t) for t in set(topicos)} == esperado


def test_data_up_se_guarda_con_la_hora_del_equipo(db: Session) -> None:
    _ingerir(db, MagicMock())

    filas = db.query(LecturaVariableAutomateModel).order_by(
        LecturaVariableAutomateModel.t_utc, LecturaVariableAutomateModel.variable_id
    )
    assert [(f.t_utc, f.variable_id, f.valor) for f in filas] == [
        (datetime(2026, 1, 1, hora, minuto, tzinfo=timezone.utc), variable, valor)
        for hora, minuto in [(21, 30), (22, 20), (22, 35)]
        for variable, valor in [(101, 154083.0), (105, 10400.0)]
    ]
    assert all(f.hora_confiable for f in filas)


def test_tres_horas_distintas_con_el_mismo_total_no_son_produccion(db: Session) -> None:
    _ingerir(db, MagicMock())
    _ingerir(db, MagicMock())  # reenvío completo: no duplica

    assert db.query(LecturaVariableAutomateModel).count() == 6
    caso = CalcularProduccionAutomateUseCase(MySQLLecturasVariableAutomateRepository(db), VariablesAutomate())
    resultado = caso.ejecutar(
        DISPOSITIVO, datetime(2026, 1, 1, tzinfo=timezone.utc), datetime(2026, 1, 3, tzinfo=timezone.utc)
    )
    assert (resultado.unidades, resultado.reinicios, resultado.retrocesos, resultado.lecturas) == (0, 0, 0, 3)


def test_inst_io_e_inst_block_se_reconocen_sin_generar_estados_ni_produccion(db: Session) -> None:
    logger = MagicMock()
    _, estados = _ingerir(db, logger, repo_cargas=FakeCargasRepo(contactor_de_prueba(1)))

    formatos = [
        x.kwargs["formato"] for x in logger.warning.call_args_list if x.args[0] == "automate_formato_sin_soporte"
    ]
    assert sorted(formatos) == ["inst/block", "inst/io"]
    assert (
        estados.listar_por_ventana(
            DISPOSITIVO, 1, datetime(2000, 1, 1, tzinfo=timezone.utc), datetime(2100, 1, 1, tzinfo=timezone.utc)
        )
        == []
    )
    assert db.query(ProduccionAutomateModel).count() == 0


def test_onoff_es_presencia_y_ningun_dato_sensible_llega_al_log(db: Session) -> None:
    logger = MagicMock()
    dispositivo, _ = _ingerir(db, logger)

    assert dispositivo.estado == EstadoDispositivo.ONLINE
    registrado = str(logger.mock_calls)
    assert [dato for dato in DATOS_QUE_NO_VAN_AL_LOG if dato in registrado] == []
