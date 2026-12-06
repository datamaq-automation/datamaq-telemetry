"""tests/unit/test_automate_zona_horaria.py — Marca `t` del Automate con zona configurable (issue #291, punto 1).

El protocolo documenta `t` como `2026-09-11 11:00:00`, sin zona. Eso se interpreta en AUTOMATE_TZ y queda
marcado como hora no confiable. Epoch e ISO con zona son confiables.
"""

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command
from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.domain.automate.servicios import interpretar_marca_de_tiempo
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import MacAddress
from src.infrastructure.settings.config import ConfiguracionInvalidaError, Settings
from tests.fakes.automate import FakeEstadosEntradaAutomateRepo as EstadosEnMemoria
from tests.fakes.cargas import FakeCargasRepo as CargasEnMemoria
from tests.helpers.automate import contactor_de_prueba as _contactor

ARGENTINA = "America/Argentina/Buenos_Aires"
MAC = "AABBCCDDEEFF"
RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _estado_limpio() -> None:
    IngestarAutomateUseCase.limpiar_estado()


def test_sin_zona_se_interpreta_en_la_zona_del_equipo_y_queda_no_confiable() -> None:
    marca = interpretar_marca_de_tiempo("2026-11-22 10:00:00", ARGENTINA)

    assert marca is not None
    assert marca.instante == datetime(2026, 11, 22, 13, 0, tzinfo=timezone.utc)  # Argentina es UTC-3
    assert marca.confiable is False


def test_con_zona_explicita_es_confiable_y_no_depende_de_la_zona_configurada() -> None:
    marca = interpretar_marca_de_tiempo("2026-11-22T10:00:00Z", ARGENTINA)

    assert marca is not None
    assert marca.instante == datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)
    assert marca.confiable is True


def test_con_offset_distinto_de_la_zona_del_equipo_se_respeta_el_offset() -> None:
    marca = interpretar_marca_de_tiempo("2026-11-22T10:00:00-03:00", "UTC")

    assert marca is not None
    assert marca.instante == datetime(2026, 11, 22, 13, 0, tzinfo=timezone.utc)
    assert marca.confiable is True


@pytest.mark.parametrize("epoch", [1786000000, 1786000000000])
def test_epoch_en_segundos_o_milisegundos_es_confiable(epoch: int) -> None:
    marca = interpretar_marca_de_tiempo(epoch, ARGENTINA)

    assert marca is not None
    assert marca.instante == datetime.fromtimestamp(1786000000, tz=timezone.utc)
    assert marca.confiable is True


@pytest.mark.parametrize("basura", [None, True, "no es fecha", 12, ""])
def test_valores_ilegibles_no_producen_marca(basura: object) -> None:
    assert interpretar_marca_de_tiempo(basura, ARGENTINA) is None


def test_settings_acepta_zona_iana_y_rechaza_una_inventada() -> None:
    assert Settings(AUTOMATE_TZ=ARGENTINA).AUTOMATE_TZ == ARGENTINA
    assert Settings().AUTOMATE_TZ == "UTC"
    with pytest.raises(ConfiguracionInvalidaError):
        Settings(AUTOMATE_TZ="Marte/Olympus")


def test_ingesta_guarda_la_bandera_de_hora_no_confiable() -> None:
    repo = MagicMock()
    repo.obtener_por_uid.return_value = Dispositivo(
        id="auto-uuid-1", device_uid=MacAddress(MAC), nombre="A", modelo="Automate24V4M"
    )
    repo.guardar.side_effect = lambda d: d
    estados = EstadosEnMemoria()
    caso = IngestarAutomateUseCase(
        repo_dispositivos=repo,
        repo_cargas=CargasEnMemoria(_contactor(3)),
        repo_estados=estados,
        desvio_maximo_s=1e9,
        zona_automate=ARGENTINA,
    )

    # Hora sin zona: la del equipo, en Argentina.
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": "2026-11-22 10:00:00", "v": 1})
    # Hora con zona: confiable.
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": "2026-11-22T13:00:05Z", "v": 0})

    assert [f.hora_confiable for f in estados.filas] == [False, True]
    assert estados.filas[0].t_utc == datetime(2026, 11, 22, 13, 0, tzinfo=timezone.utc)


def test_migracion_hora_confiable_existe_y_se_revierte(tmp_path, monkeypatch) -> None:
    db = tmp_path / "zona.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db}")
    engine = create_engine(f"sqlite:///{db}")
    cfg = Config(str(RAIZ / "alembic.ini"))

    command.upgrade(cfg, "3a4b5c6d7e8f")
    assert "hora_confiable" in {c["name"] for c in inspect(engine).get_columns("estados_entrada_automate")}

    command.downgrade(cfg, "9b8c7d6e5f4a")
    assert "hora_confiable" not in {c["name"] for c in inspect(engine).get_columns("estados_entrada_automate")}
