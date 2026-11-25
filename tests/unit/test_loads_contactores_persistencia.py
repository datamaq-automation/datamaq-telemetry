"""tests/unit/test_loads_contactores_persistencia.py — Columnas de contactor en `loads` (issue #289, punto 1).

Repositorio SQL sobre SQLite en memoria: ida y vuelta de los campos nuevos y la unicidad de canal por autómata.
"""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.domain.cargas.entities import Carga
from src.domain.cargas.value_objects import FormaArranque, TipoProcesoCarga
from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.models_cargas import LoadModel
from src.infrastructure.sqlalchemy.repositories.cargas_repository import MySQLCargasRepository

MEDIDOR = "a01b1642-ed29-4c3e-a793-f57de09504f8"
AUTOMATE = "b7c1e2d3-0000-4000-8000-000000000001"


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _carga(id_: str, nombre: str, **extra) -> Carga:
    return Carga(id=id_, dispositivo_id=MEDIDOR, nombre=nombre, potencia_nominal_w=75000.0, **extra)


def test_campos_de_contactor_hacen_ida_y_vuelta(db: Session) -> None:
    repo = MySQLCargasRepository(db)
    repo.guardar(
        _carga(
            "bomba-pasta-1",
            "Bomba de pasta 1",
            nodo_alimentacion_id="node-trafo-2",
            automate_device_id=AUTOMATE,
            canal_entrada=7,
            tipo_proceso=TipoProcesoCarga.BOMBA_PASTA,
            forma_arranque=FormaArranque.ESTRELLA_TRIANGULO,
        )
    )

    leida = repo.obtener_por_id("bomba-pasta-1")

    assert leida is not None
    assert leida.nodo_alimentacion_id == "node-trafo-2"
    assert leida.automate_device_id == AUTOMATE
    assert leida.canal_entrada == 7
    assert leida.tipo_proceso is TipoProcesoCarga.BOMBA_PASTA
    assert leida.forma_arranque is FormaArranque.ESTRELLA_TRIANGULO
    assert leida.potencia_nominal_w == 75000.0


def test_carga_sin_contactor_devuelve_nulos(db: Session) -> None:
    repo = MySQLCargasRepository(db)
    repo.guardar(_carga("hornalla", "Hornalla"))

    leida = repo.obtener_por_id("hornalla")

    assert leida is not None
    assert leida.canal_entrada is None
    assert leida.automate_device_id is None
    assert leida.tipo_proceso is None
    assert leida.forma_arranque is None


def test_obtener_por_canal_automate_encuentra_la_carga_conectada(db: Session) -> None:
    repo = MySQLCargasRepository(db)
    repo.guardar(_carga("bomba-agua-1", "Bomba de agua 1", automate_device_id=AUTOMATE, canal_entrada=2))

    encontrada = repo.obtener_por_canal_automate(AUTOMATE, 2)
    libre = repo.obtener_por_canal_automate(AUTOMATE, 3)

    assert encontrada is not None and encontrada.id == "bomba-agua-1"
    assert libre is None


def test_mismo_canal_en_el_mismo_automate_no_se_duplica(db: Session) -> None:
    db.add(LoadModel(id="c-1", device_id=MEDIDOR, name="Motor A", automate_device_id=AUTOMATE, canal_entrada=4))
    db.commit()
    db.add(LoadModel(id="c-2", device_id=MEDIDOR, name="Motor B", automate_device_id=AUTOMATE, canal_entrada=4))

    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_cargas_sin_automate_no_chocan_por_canal_nulo(db: Session) -> None:
    db.add(LoadModel(id="c-1", device_id=MEDIDOR, name="Motor A", nameplate_power_w=Decimal("1000")))
    db.add(LoadModel(id="c-2", device_id=MEDIDOR, name="Motor B", nameplate_power_w=Decimal("2000")))
    db.commit()

    assert db.query(LoadModel).count() == 2
