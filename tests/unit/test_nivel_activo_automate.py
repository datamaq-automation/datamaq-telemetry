"""tests/unit/test_nivel_activo_automate.py — Nivel activo por canal del Automate (issue #289, punto 4).

Un contacto NA puede leerse como 1 o como 0 según el cableado. `nivel_activo` dice qué nivel crudo es «cerrado».
"""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pydantic
import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from src.application.dtos.carga_dto import CargaUpdateDTO
from src.application.use_cases.gestionar_cargas import GestionarCargasUseCase
from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.domain.cargas.entities import Carga
from src.domain.cargas.exceptions import CanalAutomateInvalidoError
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import MacAddress
from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.repositories.cargas_repository import MySQLCargasRepository
from tests.fakes.automate import FakeEstadosEntradaAutomateRepo as EstadosEnMemoria
from tests.fakes.cargas import FakeCargasRepo as CargasEnMemoria
from tests.helpers.automate import instante_automate as _t

RAIZ = Path(__file__).resolve().parents[2]
AUTOMATE = "auto-uuid-1"
MAC = "AABBCCDDEEFF"


def _carga(nivel: int = 1, canal: int = 3) -> Carga:
    return Carga(
        id=f"motor-{canal}-{nivel}",
        dispositivo_id="medidor",
        nombre=f"Motor {canal}",
        automate_device_id=AUTOMATE,
        canal_entrada=canal,
        nivel_activo=nivel,
    )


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


def test_nivel_activo_por_defecto_es_1() -> None:
    assert Carga(id="c", dispositivo_id="m", nombre="x").nivel_activo == 1


@pytest.mark.parametrize("nivel", [0, 1])
def test_nivel_activo_acepta_0_y_1(nivel: int) -> None:
    assert _carga(nivel=nivel).nivel_activo == nivel


@pytest.mark.parametrize("nivel", [2, -1])
def test_nivel_activo_rechaza_otros_valores(nivel: int) -> None:
    with pytest.raises(CanalAutomateInvalidoError):
        _carga(nivel=nivel)


def test_dto_rechaza_nivel_fuera_de_0_y_1() -> None:
    with pytest.raises(pydantic.ValidationError):
        CargaUpdateDTO(nivel_activo=2)


def test_actualizacion_aplica_nivel_activo() -> None:
    repo = CargasEnMemoria(Carga(id="c", dispositivo_id="m", nombre="Motor"))
    resultado = GestionarCargasUseCase(repo).actualizar_carga("c", CargaUpdateDTO(nivel_activo=0))
    assert resultado.nivel_activo == 0


def test_nivel_activo_se_persiste_y_vuelve(db: Session) -> None:
    repo = MySQLCargasRepository(db)
    repo.guardar(_carga(nivel=0))
    assert repo.obtener_por_id("motor-3-0").nivel_activo == 0  # type: ignore[union-attr]


def test_contacto_na_leido_como_cero_se_interpreta_como_cerrado() -> None:
    # Con nivel_activo=0, un 0 crudo significa contacto cerrado: el motor está en marcha.
    disp = Dispositivo(id=AUTOMATE, device_uid=MacAddress(MAC), nombre="Automate", modelo="Automate24V4M")
    repo = MagicMock()
    repo.obtener_por_uid.return_value = disp
    repo.guardar.side_effect = lambda d: d
    estados = EstadosEnMemoria()
    caso = IngestarAutomateUseCase(
        repo_dispositivos=repo,
        repo_cargas=CargasEnMemoria(_carga(nivel=0)),
        repo_estados=estados,
        desvio_maximo_s=1e9,
    )
    base = datetime.now(timezone.utc) - timedelta(seconds=30)

    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": _t(base=base), "v": 0})
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 3, "t": _t(base=base + timedelta(seconds=5)), "v": 1})

    assert [f.valor for f in estados.filas] == [True, False]


def test_canal_sin_contactor_usa_nivel_1_como_activo() -> None:
    disp = Dispositivo(id=AUTOMATE, device_uid=MacAddress(MAC), nombre="Automate", modelo="Automate24V4M")
    repo = MagicMock()
    repo.obtener_por_uid.return_value = disp
    repo.guardar.side_effect = lambda d: d
    calculador = MagicMock()
    calculador.determinar_estado.return_value = "PARADA"
    caso = IngestarAutomateUseCase(
        repo_dispositivos=repo, calculador_cadencia=calculador, disponibilidad_use_case=MagicMock(), desvio_maximo_s=1e9
    )
    base = datetime.now(timezone.utc) - timedelta(seconds=30)

    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 1, "t": _t(base=base), "v": 0})
    caso.ejecutar(f"auto24v4m/{MAC}/inst/io/v1", {"id": 1, "t": _t(base=base + timedelta(seconds=1)), "v": 1})

    calculador.registrar_impulso.assert_called_once()


# --- Migración: una fila existente toma el default, sin reescribir datos ---------------------------


def _config() -> Config:
    return Config(str(RAIZ / "alembic.ini"))


def test_migracion_nivel_activo_respeta_filas_existentes(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "nivel.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    engine = create_engine(f"sqlite:///{db_path}")

    command.upgrade(_config(), "4f5a6b7c8d9e")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO loads (id, device_id, name, category, electrical_nature, operation_pattern, is_active, "
                "created_at, updated_at) VALUES ('vieja', 'medidor', 'Carga previa', 'OTROS', 'MIXTA', "
                "'INDETERMINADO', 1, '2026-11-01 00:00:00', '2026-11-01 00:00:00')"
            )
        )

    command.upgrade(_config(), "9b8c7d6e5f4a")
    with engine.connect() as conn:
        nivel = conn.execute(text("SELECT nivel_activo FROM loads WHERE id = 'vieja'")).scalar()
    assert nivel == 1

    command.downgrade(_config(), "4f5a6b7c8d9e")
    assert "nivel_activo" not in {c["name"] for c in inspect(engine).get_columns("loads")}
