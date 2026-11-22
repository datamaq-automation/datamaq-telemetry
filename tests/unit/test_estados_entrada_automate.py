"""tests/unit/test_estados_entrada_automate.py — Estados de entradas del Automate (issue #289, punto 2).

Entidad, unicidad por (dispositivo, canal, t_utc) y último estado por canal, sobre SQLite en memoria.
"""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.domain.automate.entities import EstadoEntradaAutomate
from src.domain.automate.value_objects import FuenteEstadoAutomate
from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.repositories.estados_entrada_automate_repository import (
    MySQLEstadosEntradaAutomateRepository,
)

DISPOSITIVO = "auto-uuid-1"
T0 = datetime(2026, 11, 22, 10, 0, 0, 123000, tzinfo=timezone.utc)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _estado(canal: int = 3, valor: bool = True, t: datetime = T0, **extra) -> EstadoEntradaAutomate:
    return EstadoEntradaAutomate(
        dispositivo_id=DISPOSITIVO,
        canal=canal,
        valor=valor,
        t_utc=t,
        fuente=FuenteEstadoAutomate.INST,
        recibido_en=t + timedelta(seconds=1),
        **extra,
    )


def test_entidad_rechaza_canal_fuera_de_rango() -> None:
    with pytest.raises(ValueError):
        _estado(canal=13)


def test_entidad_rechaza_marca_de_tiempo_sin_zona() -> None:
    with pytest.raises(ValueError):
        EstadoEntradaAutomate(
            dispositivo_id=DISPOSITIVO,
            canal=1,
            valor=True,
            t_utc=datetime(2026, 11, 22, 10, 0, 0),
            fuente=FuenteEstadoAutomate.INST,
            recibido_en=T0,
        )


def test_guardar_y_leer_el_ultimo_estado_del_canal(db: Session) -> None:
    repo = MySQLEstadosEntradaAutomateRepository(db)
    repo.guardar(_estado(valor=False, t=T0))
    repo.guardar(_estado(valor=True, t=T0 + timedelta(seconds=30), seq=7))

    ultimo = repo.ultimo_estado(DISPOSITIVO, 3)

    assert ultimo is not None
    assert ultimo.valor is True
    assert ultimo.seq == 7
    assert ultimo.t_utc == T0 + timedelta(seconds=30)
    assert ultimo.fuente is FuenteEstadoAutomate.INST


def test_milisegundos_sobreviven_al_guardar(db: Session) -> None:
    repo = MySQLEstadosEntradaAutomateRepository(db)
    repo.guardar(_estado(t=T0))

    assert repo.ultimo_estado(DISPOSITIVO, 3).t_utc == T0  # type: ignore[union-attr]


def test_mismo_instante_no_se_duplica(db: Session) -> None:
    repo = MySQLEstadosEntradaAutomateRepository(db)

    assert repo.guardar(_estado(t=T0)) is True
    assert repo.guardar(_estado(t=T0, valor=False)) is False
    assert repo.ultimo_estado(DISPOSITIVO, 3).valor is True  # type: ignore[union-attr]


def test_canales_distintos_son_independientes(db: Session) -> None:
    repo = MySQLEstadosEntradaAutomateRepository(db)
    repo.guardar(_estado(canal=3, valor=True, t=T0))
    repo.guardar(_estado(canal=4, valor=False, t=T0))

    assert repo.ultimo_estado(DISPOSITIVO, 3).valor is True  # type: ignore[union-attr]
    assert repo.ultimo_estado(DISPOSITIVO, 4).valor is False  # type: ignore[union-attr]
    assert repo.ultimo_estado(DISPOSITIVO, 5) is None


def test_desvio_de_reloj_queda_marcado(db: Session) -> None:
    repo = MySQLEstadosEntradaAutomateRepository(db)
    repo.guardar(_estado(t=T0, desvio_reloj=True))

    assert repo.ultimo_estado(DISPOSITIVO, 3).desvio_reloj is True  # type: ignore[union-attr]
