"""tests/unit/infrastructure/test_facility_layout_persistence.py — Pruebas de persistencia relacional para zonas y layouts de planta (issue #326)."""

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.infrastructure.sqlalchemy.models import (
    DeviceModel,
    FacilityDeviceLayoutModel,
    FacilityModel,
    FacilityZoneModel,
    OrganizationModel,
)
from tests.helpers.esquema import crear_esquema


def _cargar_modulo_migracion_layout():
    ruta = (
        Path(__file__).parent.parent.parent.parent
        / "alembic"
        / "versions"
        / "c2d3e4f5a6b7_add_facility_zones_and_device_layouts.py"
    )
    spec = importlib.util.spec_from_file_location("migracion_layout", str(ruta))
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def db_session():
    """Sesión SQLite en memoria con el esquema Base completo y soporte de FKs."""
    engine = create_engine("sqlite:///:memory:")
    # Habilitar claves foráneas en SQLite
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys = ON")
    crear_esquema(engine)
    with Session(engine) as session:
        yield session


def _crear_organizacion_y_planta(db_session: Session) -> tuple[OrganizationModel, FacilityModel]:
    org = OrganizationModel(
        id="org-test-1",
        nombre="Industrias Test",
    )
    db_session.add(org)
    planta = FacilityModel(
        id="facility-1",
        organization_id="org-test-1",
        name="Planta Central",
    )
    db_session.add(planta)
    db_session.commit()
    return org, planta


def _crear_dispositivo(db_session: Session, device_id: str, facility_id: str) -> DeviceModel:
    dev = DeviceModel(
        id=device_id,
        facility_id=facility_id,
        device_uid=f"MAC_{device_id}",
        name=f"Medidor {device_id}",
    )
    db_session.add(dev)
    db_session.commit()
    return dev


def test_facility_zones_persistencia(db_session: Session):
    """Verifica que FacilityZoneModel persista y recupere coordenadas y dimensiones."""
    _, planta = _crear_organizacion_y_planta(db_session)

    zona = FacilityZoneModel(
        id="zone-1",
        facility_id=planta.id,
        nombre="Nave Transformadores",
        posicion_x=10.5,
        posicion_y=20.0,
        ancho=30.0,
        alto=40.0,
    )
    db_session.add(zona)
    db_session.commit()

    recuperada = db_session.scalar(select(FacilityZoneModel).where(FacilityZoneModel.id == "zone-1"))
    assert recuperada is not None
    assert recuperada.nombre == "Nave Transformadores"
    assert recuperada.posicion_x == 10.5
    assert recuperada.facility_id == planta.id
    assert recuperada.facility.name == "Planta Central"


def test_facility_device_layouts_persistencia_con_zona(db_session: Session):
    """Verifica la persistencia de layout de dispositivo vinculado a una zona."""
    _, planta = _crear_organizacion_y_planta(db_session)
    _crear_dispositivo(db_session, "DEV_MTR_001", planta.id)

    zona = FacilityZoneModel(
        id="zone-a",
        facility_id=planta.id,
        nombre="Sala de Máquinas",
        posicion_x=5.0,
        posicion_y=5.0,
        ancho=25.0,
        alto=25.0,
    )
    db_session.add(zona)

    layout = FacilityDeviceLayoutModel(
        id="lay-dev-1",
        facility_id=planta.id,
        device_id="DEV_MTR_001",
        zona_id="zone-a",
        posicion_x=12.0,
        posicion_y=18.0,
    )
    db_session.add(layout)
    db_session.commit()

    recuperado = db_session.scalar(select(FacilityDeviceLayoutModel).where(FacilityDeviceLayoutModel.id == "lay-dev-1"))
    assert recuperado is not None
    assert recuperado.device_id == "DEV_MTR_001"
    assert recuperado.zona_id == "zone-a"
    assert recuperado.zone is not None
    assert recuperado.zone.nombre == "Sala de Máquinas"


def test_unicidad_facility_id_y_device_id(db_session: Session):
    """Verifica que no se pueda registrar dos veces el mismo device_id en la misma planta."""
    _, planta = _crear_organizacion_y_planta(db_session)
    _crear_dispositivo(db_session, "DEV_DUP", planta.id)

    lay1 = FacilityDeviceLayoutModel(
        id="lay-1",
        facility_id=planta.id,
        device_id="DEV_DUP",
        posicion_x=10.0,
        posicion_y=10.0,
    )
    lay2 = FacilityDeviceLayoutModel(
        id="lay-2",
        facility_id=planta.id,
        device_id="DEV_DUP",
        posicion_x=20.0,
        posicion_y=20.0,
    )
    db_session.add(lay1)
    db_session.commit()

    db_session.add(lay2)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_eliminacion_cascada_desde_facility(db_session: Session):
    """Verifica que eliminar una planta elimine en cascada sus zonas y layouts."""
    _, planta = _crear_organizacion_y_planta(db_session)
    _crear_dispositivo(db_session, "DEV_CASC", planta.id)

    zona = FacilityZoneModel(
        id="zone-casc",
        facility_id=planta.id,
        nombre="Zona Cascada",
        posicion_x=0.0,
        posicion_y=0.0,
        ancho=10.0,
        alto=10.0,
    )
    layout = FacilityDeviceLayoutModel(
        id="lay-casc",
        facility_id=planta.id,
        device_id="DEV_CASC",
        zona_id="zone-casc",
        posicion_x=5.0,
        posicion_y=5.0,
    )
    db_session.add_all([zona, layout])
    db_session.commit()

    db_session.delete(planta)
    db_session.commit()

    assert db_session.scalar(select(FacilityZoneModel).where(FacilityZoneModel.id == "zone-casc")) is None
    assert (
        db_session.scalar(select(FacilityDeviceLayoutModel).where(FacilityDeviceLayoutModel.id == "lay-casc")) is None
    )


def test_migracion_metadatos_declarativos():
    """Valida los identificadores y relaciones lineales de la migración."""
    modulo = _cargar_modulo_migracion_layout()
    assert modulo.revision == "c2d3e4f5a6b7"
    assert modulo.down_revision == "b1c2d3e4f5a6"
    assert hasattr(modulo, "upgrade")
    assert hasattr(modulo, "downgrade")
