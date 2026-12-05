"""tests/unit/test_ingestar_automate_data_up.py — Ingesta de los formatos de fw V1.4.1 (#540, #546).

DATOS SINTÉTICOS: los payloads se armaron a partir de la descripción de los Issues, no de una captura del
equipo. La estructura interna de `inst/io`, `rt/io`, `inst/block` y `datalogger` es inventada a propósito
para comprobar que se reconocen sin interpretarlos.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

import src.infrastructure.sqlalchemy.models  # noqa: F401  # antes de models_automate: ciclo preexistente
from src.application.use_cases.calcular_produccion_automate import CalcularProduccionAutomateUseCase
from src.application.use_cases.ingesta.avisos_automate import LimitadorAvisos, campos_seguros
from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.domain.automate.produccion import ProduccionDerivada
from src.domain.automate.value_objects import VariablesAutomate
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import MacAddress
from src.infrastructure.paho_mqtt.decodificacion_payload import decodificar_payload
from src.infrastructure.paho_mqtt.ingesta_sin_escritura import sin_escritura_si
from src.infrastructure.sqlalchemy.models_automate import LecturaVariableAutomateModel, ProduccionAutomateModel
from src.infrastructure.sqlalchemy.repositories.lecturas_variable_automate_repository import (
    MySQLLecturasVariableAutomateRepository,
)
from src.infrastructure.sqlalchemy.repositories.produccion_automate_repository import MySQLProduccionAutomateRepository
from tests.fakes.automate import FakeEstadosEntradaAutomateRepo
from tests.fakes.cargas import FakeCargasRepo
from tests.helpers.automate import contactor_de_prueba
from tests.helpers.esquema import crear_esquema

MAC = "AABBCCDDEEFF"
DISPOSITIVO = "auto-uuid-1"
DATA_UP = f"auto24v4m/{MAC}/data/up/v1"
ARGENTINA = timezone(timedelta(hours=-3))
BASE = datetime(2026, 1, 15, 23, 50, 0, tzinfo=ARGENTINA)  # sintético, cerca del reinicio diario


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


def _caso(db: Session, **kwargs) -> IngestarAutomateUseCase:
    repo_disp = MagicMock()
    repo_disp.obtener_por_uid.return_value = Dispositivo(
        id=DISPOSITIVO, device_uid=MacAddress(MAC), nombre="Automate", modelo="Automate24V4M"
    )
    repo_disp.guardar.side_effect = lambda d: d
    kwargs.setdefault("repo_lecturas", MySQLLecturasVariableAutomateRepository(db))
    kwargs.setdefault("repo_produccion", MySQLProduccionAutomateRepository(db))
    return IngestarAutomateUseCase(repo_dispositivos=repo_disp, desvio_maximo_s=1e12, **kwargs)


def _t(segundos: int) -> str:
    return (BASE + timedelta(seconds=segundos)).isoformat()


def _msg(segundos: int, total: object, diario: object = None) -> list[dict]:
    items = [{"id": 101, "t": _t(segundos), "v": total}]
    if diario is not None:
        items.append({"id": 105, "t": _t(segundos), "v": diario})
    return items


def _produccion(db: Session, desde: int = 0, hasta: int = 100_000) -> ProduccionDerivada:
    caso = CalcularProduccionAutomateUseCase(MySQLLecturasVariableAutomateRepository(db), VariablesAutomate())
    return caso.ejecutar(DISPOSITIVO, BASE + timedelta(seconds=desde), BASE + timedelta(seconds=hasta))


def _eventos(logger: MagicMock) -> list[str]:
    return [llamada.args[0] for llamada in logger.warning.call_args_list]


def test_data_up_guarda_los_valores_crudos_en_utc(db: Session) -> None:
    _caso(db).ejecutar(DATA_UP, _msg(0, 500, 20))

    filas = db.query(LecturaVariableAutomateModel).order_by(LecturaVariableAutomateModel.variable_id).all()
    assert [(f.variable_id, f.valor) for f in filas] == [(101, 500), (105, 20)]
    assert filas[0].t_utc == datetime(2026, 1, 16, 2, 50, tzinfo=timezone.utc)
    assert filas[0].hora_confiable is True


def test_un_reenvio_no_duplica_filas_ni_produccion(db: Session) -> None:
    caso = _caso(db)
    for _ in range(3):
        caso.ejecutar(DATA_UP, _msg(0, 500))
        caso.ejecutar(DATA_UP, _msg(30, 505))

    assert db.query(LecturaVariableAutomateModel).count() == 2
    assert _produccion(db).unidades == 5


def test_mensajes_fuera_de_orden_y_corte(db: Session) -> None:
    caso = _caso(db)
    for segundos, total in [(3600, 900), (30, 503), (0, 500)]:
        caso.ejecutar(DATA_UP, _msg(segundos, total))

    assert _produccion(db).unidades == 400


def test_un_reinicio_del_proceso_no_pierde_ni_duplica(db: Session) -> None:
    _caso(db).ejecutar(DATA_UP, _msg(0, 500))
    IngestarAutomateUseCase.limpiar_estado()
    caso = _caso(db)
    caso.ejecutar(DATA_UP, _msg(0, 500))
    caso.ejecutar(DATA_UP, _msg(30, 507))

    assert _produccion(db).unidades == 7


def test_el_reinicio_diario_no_afecta_la_produccion_del_total(db: Session) -> None:
    caso = _caso(db)
    caso.ejecutar(DATA_UP, _msg(480, 1000, 300))  # 23:58
    caso.ejecutar(DATA_UP, _msg(600, 1004, 2))  # 00:00, el diario ya volvió a empezar

    resultado = _produccion(db)
    assert (resultado.unidades, resultado.reinicios) == (4, 0)


def test_reinicio_del_contador_total(db: Session) -> None:
    caso = _caso(db)
    for segundos, total in [(0, 500), (30, 2), (60, 6)]:
        caso.ejecutar(DATA_UP, _msg(segundos, total))

    resultado = _produccion(db)
    assert (resultado.unidades, resultado.reinicios) == (6, 1)


def test_ventanas_contiguas_no_pierden_ni_repiten_el_borde(db: Session) -> None:
    caso = _caso(db)
    for segundos, total in [(0, 10), (30, 15), (60, 22), (90, 30)]:
        caso.ejecutar(DATA_UP, _msg(segundos, total))

    assert _produccion(db, 0, 60).unidades == 5
    assert _produccion(db, 60, 120).unidades == 15


def test_dos_valores_en_el_mismo_segundo_se_guardan_los_dos(db: Session) -> None:
    caso = _caso(db)
    caso.ejecutar(DATA_UP, _msg(0, 4))
    caso.ejecutar(DATA_UP, _msg(30, 6))
    caso.ejecutar(DATA_UP, _msg(30, 5))

    assert db.query(LecturaVariableAutomateModel).count() == 3
    assert _produccion(db).unidades == 2


def test_v_como_texto_se_acepta_y_lo_no_interpretable_se_avisa(db: Session) -> None:
    logger = MagicMock()
    caso = _caso(db, logger=logger)
    caso.ejecutar(DATA_UP, [*_msg(0, "500"), *_msg(30, "sin dato"), *_msg(60, -1), {"id": 101, "v": 3}])

    assert [f.valor for f in db.query(LecturaVariableAutomateModel).all()] == [500]
    assert _eventos(logger).count("automate_lectura_invalida") == 2  # un aviso por motivo


@pytest.mark.parametrize("payload", [{}, {"used": [], "free": []}, "texto", [1], [{"v": 1}], [{"id": "101"}], []])
def test_data_up_con_forma_desconocida_no_rompe_ni_guarda(db: Session, payload: object) -> None:
    _caso(db, logger=MagicMock()).ejecutar(DATA_UP, payload)

    assert db.query(LecturaVariableAutomateModel).count() == 0


def test_variable_desconocida_se_guarda_y_avisa_una_sola_vez(db: Session) -> None:
    logger = MagicMock()
    caso = _caso(db, logger=logger)
    caso.ejecutar(DATA_UP, [{"id": 7, "t": _t(0), "v": 1}])
    caso.ejecutar(DATA_UP, [{"id": 7, "t": _t(30), "v": 0}])

    assert db.query(LecturaVariableAutomateModel).count() == 2
    assert _eventos(logger).count("automate_variable_desconocida") == 1


@pytest.mark.parametrize("subtopico", ["inst/io/v1", "rt/io/v1", "inst/block/v1"])
def test_formatos_sin_muestras_se_avisan_sin_volcar_valores(db: Session, subtopico: str) -> None:
    logger = MagicMock()
    payload = {"used": [{"t": "P1", "ip": "10.1.2.3"}], "free": [], "correo@example.com": 1}
    _caso(db, logger=logger).ejecutar(f"auto24v4m/{MAC}/{subtopico}", payload)

    assert "automate_formato_sin_soporte" in _eventos(logger)
    assert "10.1.2.3" not in str(logger.mock_calls)
    assert "example.com" not in str(logger.mock_calls)


def test_eventos_digitales_en_el_mismo_segundo_no_se_pierden_ni_se_duplican(db: Session) -> None:
    estados = FakeEstadosEntradaAutomateRepo()
    caso = _caso(
        db,
        repo_estados=estados,
        repo_cargas=FakeCargasRepo(contactor_de_prueba(3)),
        variables=VariablesAutomate(digitales=((7, 3),)),
    )
    flancos = [{"id": 7, "t": _t(0), "v": v} for v in (0, 1, 0)]
    caso.ejecutar(DATA_UP, flancos)
    caso.ejecutar(DATA_UP, flancos)

    guardados = estados.listar_por_ventana(DISPOSITIVO, 3, BASE, BASE + timedelta(seconds=1))
    assert [e.valor for e in guardados] == [False, True, False]


def test_flancos_del_mismo_segundo_en_mensajes_separados(db: Session) -> None:
    estados = FakeEstadosEntradaAutomateRepo()
    caso = _caso(db, repo_estados=estados, repo_cargas=FakeCargasRepo(contactor_de_prueba(3)))
    topico = f"auto24v4m/{MAC}/inst/io/v1"
    for nivel in (0, 1, 0, 1):  # el segundo par repite lo anterior: reenvío
        caso.ejecutar(topico, {"id": 3, "t": _t(0), "v": nivel})

    guardados = estados.listar_por_ventana(DISPOSITIVO, 3, BASE, BASE + timedelta(seconds=1))
    assert [e.valor for e in guardados] == [False, True]


def test_los_eventos_de_data_up_no_alimentan_el_conteo_legado(db: Session) -> None:
    caso = _caso(db, variables=VariablesAutomate(digitales=((7, 1),)))
    for segundos, nivel in enumerate([0, 1, 0, 1]):
        caso.ejecutar(DATA_UP, [{"id": 7, "t": _t(segundos), "v": nivel}])

    assert db.query(ProduccionAutomateModel).count() == 0


def test_con_la_persistencia_apagada_no_se_escribe(db: Session) -> None:
    repo = sin_escritura_si(True, MySQLLecturasVariableAutomateRepository(db))
    _caso(db, repo_lecturas=repo).ejecutar(DATA_UP, _msg(0, 500))

    assert db.query(LecturaVariableAutomateModel).count() == 0


def test_status_no_registra_nada_del_payload(db: Session) -> None:
    logger = MagicMock()
    _caso(db, logger=logger).ejecutar(f"auto24v4m/{MAC}/status/v1", {"ip": "10.1.2.3"})

    assert "10.1.2.3" not in str(logger.mock_calls)


def test_datalogger_binario_se_avisa_sin_volcarlo() -> None:
    logger = MagicMock()
    topico = f"auto24v4m/{MAC}/datalogger/v1"
    for _ in range(3):
        assert decodificar_payload(topico, b"\xff\x00\x10secreto", 1000, logger) is None

    assert _eventos(logger) == ["automate_datalogger_binario_sin_soporte"]
    assert "secreto" not in str(logger.mock_calls)
    logger.exception.assert_not_called()


def test_el_aviso_acotado_vuelve_a_salir_pasada_la_ventana() -> None:
    reloj = iter([0.0, 1.0, 2.0, 700.0])
    limitador = LimitadorAvisos(ventana_s=600, reloj=lambda: next(reloj))
    logger = MagicMock()
    for _ in range(4):
        limitador.avisar(logger, "evento", ("dev",))

    assert [llamada.kwargs["omitidos"] for llamada in logger.warning.call_args_list] == [0, 2]


def test_campos_seguros_solo_devuelve_nombres_con_forma_de_identificador() -> None:
    assert campos_seguros([{"used": 1, "a@b.com": 2, "10.0.0.1": 3}, "x"]) == ["used"]
