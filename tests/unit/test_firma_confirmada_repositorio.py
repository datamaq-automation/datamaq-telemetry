"""tests/unit/test_firma_confirmada_repositorio.py — Lectura de firmas CONFIRMADA, con SQLite en memoria."""

from collections.abc import Iterator
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.domain.cargas.value_objects import OrigenFirma
from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.models_cargas import LoadModel
from src.infrastructure.sqlalchemy.repositories.cargas_repository import MySQLCargasRepository

MEDIDOR = "a01b1642-ed29-4c3e-a793-f57de09504f8"
AHORA = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def test_firma_con_origen_confirmada_se_lee_sin_error(db: Session) -> None:
    db.add(
        LoadModel(
            id="c-bomba",
            device_id=MEDIDOR,
            name="Bomba 2",
            signature_power_w=Decimal("37000.00"),
            signature_dispersion_w=Decimal("2000.00"),
            signature_reactive_var=Decimal("40000.00"),
            signature_source="CONFIRMADA",
            signature_samples=12,
            signature_measured_at=AHORA,
        )
    )
    db.commit()

    (carga,) = MySQLCargasRepository(db).listar_por_dispositivo(MEDIDOR)

    assert carga.firma is not None
    assert carga.firma.origen == OrigenFirma.CONFIRMADA
    assert carga.firma.potencia_w == pytest.approx(37000.0)


def test_origen_desconocido_sigue_siendo_error(db: Session) -> None:
    # Un valor fuera del enum no debe pasar en silencio: la lectura tiene que fallar.
    db.add(
        LoadModel(
            id="c-rara",
            device_id=MEDIDOR,
            name="Rara",
            signature_power_w=Decimal("1000.00"),
            signature_source="DESCONOCIDA",
        )
    )
    db.commit()

    with pytest.raises(ValueError):
        MySQLCargasRepository(db).listar_por_dispositivo(MEDIDOR)
