"""tests/unit/infrastructure/test_organization_identity_persistence.py — Pruebas de persistencia de identidad de organizaciones (issue #326)."""

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.infrastructure.sqlalchemy.models import OrganizationModel
from tests.helpers.esquema import crear_esquema


def _cargar_modulo_migracion():
    ruta = (
        Path(__file__).parent.parent.parent.parent
        / "alembic"
        / "versions"
        / "b1c2d3e4f5a6_add_identity_to_organizations.py"
    )
    spec = importlib.util.spec_from_file_location("migracion_org", str(ruta))
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def db_session():
    """Sesión SQLite en memoria con el esquema Base completo."""
    engine = create_engine("sqlite:///:memory:")
    crear_esquema(engine)
    with Session(engine) as session:
        yield session


def test_organization_model_persiste_campos_identidad(db_session: Session):
    """Verifica que OrganizationModel almacene y recupere nombre, CUIT y contactos."""
    org = OrganizationModel(
        id="org-acme",
        nombre="Industrias ACME S.A.",
        cuit="30-71234567-8",
        email_contacto="energia@acme.com.ar",
        telefono_contacto="+54 11 4444-5555",
        es_cooperativa=False,
    )
    db_session.add(org)
    db_session.commit()

    recuperada = db_session.scalar(select(OrganizationModel).where(OrganizationModel.id == "org-acme"))
    assert recuperada is not None
    assert recuperada.nombre == "Industrias ACME S.A."
    assert recuperada.cuit == "30-71234567-8"
    assert recuperada.email_contacto == "energia@acme.com.ar"
    assert recuperada.telefono_contacto == "+54 11 4444-5555"
    assert recuperada.es_cooperativa is False


def test_organization_model_permite_campos_identidad_opcionales(db_session: Session):
    """Verifica compatibilidad hacia atrás: los campos de identidad son nulleables."""
    org = OrganizationModel(id="org-legacy")
    db_session.add(org)
    db_session.commit()

    recuperada = db_session.scalar(select(OrganizationModel).where(OrganizationModel.id == "org-legacy"))
    assert recuperada is not None
    assert recuperada.nombre is None
    assert recuperada.cuit is None
    assert recuperada.email_contacto is None
    assert recuperada.telefono_contacto is None


def test_organization_model_rechaza_cuit_duplicado(db_session: Session):
    """Verifica la restricción de unicidad del CUIT a nivel de esquema."""
    org1 = OrganizationModel(id="org-1", nombre="Empresa 1", cuit="30-11111111-1")
    org2 = OrganizationModel(id="org-2", nombre="Empresa 2", cuit="30-11111111-1")

    db_session.add(org1)
    db_session.commit()

    db_session.add(org2)
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_migracion_metadatos_linealidad():
    """Valida que la migración conserve la cadena lineal exacta de Alembic."""
    migracion_org = _cargar_modulo_migracion()
    assert migracion_org.revision == "b1c2d3e4f5a6"
    assert migracion_org.down_revision == "9a48a30d4190"
    assert migracion_org.branch_labels is None
    assert migracion_org.depends_on is None
