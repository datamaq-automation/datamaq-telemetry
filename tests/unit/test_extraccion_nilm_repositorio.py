"""tests/unit/test_extraccion_nilm_repositorio.py — Lectura de P, Q y energía acumulada, con SQLite en memoria."""

from collections.abc import Iterator
from datetime import datetime, timezone
from decimal import Decimal
from itertools import count

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from src.infrastructure.sqlalchemy.models import TelemetryEnergyModel, TelemetryInstantaneousModel
from src.infrastructure.sqlalchemy.repositories.cargas_repository import (
    MySQLEnergiaAcumuladaRepository,
    MySQLSeriePotenciaRepository,
)
from tests.helpers.esquema import crear_esquema

DISPOSITIVO = "dev-beta-arriba"
OTRO = "dev-otro"
DESDE = datetime(2026, 11, 21, 3, 0, tzinfo=timezone.utc)
HASTA = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)
_PK = count(1)


def _asignar_pk(session: Session, flush_context, instances) -> None:
    """SQLite no autoincrementa PKs BigInteger; MySQL sí. Limitación del motor de test."""
    for obj in session.new:
        if isinstance(obj, (TelemetryInstantaneousModel, TelemetryEnergyModel)) and obj.id is None:
            obj.id = next(_PK)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    session = sessionmaker(bind=engine)()
    event.listen(session, "before_flush", _asignar_pk)
    try:
        yield session
    finally:
        session.close()


def _instantanea(db: Session, device_id: str, momento: datetime, p: str | None, q: str | None, confiable=True) -> None:
    db.add(
        TelemetryInstantaneousModel(
            device_id=device_id,
            recorded_at=momento,
            total_active_power=Decimal(p) if p is not None else None,
            total_reactive_power=Decimal(q) if q is not None else None,
            es_dato_confiable=confiable,
        )
    )


def _energia(db: Session, device_id: str, momento: datetime, kwh: str) -> None:
    db.add(
        TelemetryEnergyModel(
            device_id=device_id,
            recorded_at=momento,
            net_active_energy_kwh=Decimal(kwh),
        )
    )


def test_serie_incluye_q_y_filtra_no_confiables_y_fuera_de_ventana(db: Session) -> None:
    _instantanea(db, DISPOSITIVO, datetime(2026, 11, 21, 4, 0, tzinfo=timezone.utc), "1500.00", "300.00")
    _instantanea(
        db, DISPOSITIVO, datetime(2026, 11, 21, 5, 0, tzinfo=timezone.utc), "900.00", "100.00", confiable=False
    )
    _instantanea(db, DISPOSITIVO, datetime(2026, 11, 22, 6, 0, tzinfo=timezone.utc), "700.00", "50.00")
    _instantanea(db, OTRO, datetime(2026, 11, 21, 4, 0, tzinfo=timezone.utc), "10.00", "1.00")
    db.commit()

    filas = MySQLSeriePotenciaRepository(db).listar_serie_potencia(DISPOSITIVO, DESDE, HASTA, limite=10)

    assert [f.potencia_w for f in filas] == [1500.0]
    assert filas[0].potencia_reactiva_var == 300.0


def test_serie_respeta_el_limite_pedido(db: Session) -> None:
    for hora in range(3, 6):
        _instantanea(db, DISPOSITIVO, datetime(2026, 11, 21, hora, 0, tzinfo=timezone.utc), "100.00", "10.00")
    db.commit()

    filas = MySQLSeriePotenciaRepository(db).listar_serie_potencia(DISPOSITIVO, DESDE, HASTA, limite=2)

    assert len(filas) == 2


def test_energia_acumulada_devuelve_mapa_por_instante_y_solo_del_dispositivo(db: Session) -> None:
    dentro = datetime(2026, 11, 21, 4, 0, tzinfo=timezone.utc)
    _energia(db, DISPOSITIVO, dentro, "1234.500")
    _energia(db, DISPOSITIVO, datetime(2026, 11, 22, 4, 0, tzinfo=timezone.utc), "1300.000")
    _energia(db, OTRO, dentro, "9.000")
    db.commit()

    mapa = MySQLEnergiaAcumuladaRepository(db).listar_energia_acumulada_kwh(DISPOSITIVO, DESDE, HASTA)

    assert mapa == {dentro: 1234.5}
