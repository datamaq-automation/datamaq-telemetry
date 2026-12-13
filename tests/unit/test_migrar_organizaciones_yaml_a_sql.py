"""tests/unit/test_migrar_organizaciones_yaml_a_sql.py — Pruebas unitarias para ETL de migración y paridad de topología."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from scripts.migrar_organizaciones_yaml_a_sql import (
    ejecutar_migracion,
    transformar_datos_yaml,
)
from scripts.verificar_paridad_organizaciones import verificar_paridad
from src.infrastructure.sqlalchemy.models import (
    FacilityModel,
    OrganizationModel,
)
from tests.helpers.esquema import crear_esquema


@pytest.fixture
def db_session():
    """Sesión SQLite en memoria con el esquema Base completo y soporte de FKs activado."""
    engine = create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys = ON")
    crear_esquema(engine)
    with Session(engine) as session:
        # Sembrar dispositivos para satisfacer la FK facility_device_layouts.device_id y activos_unifilar.device_id -> devices.id
        from src.infrastructure.sqlalchemy.models import DeviceModel
        from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository

        repo_yaml = YamlOrganizacionesRepository(data_dir="tests/fixtures/data_sintetica")
        dev_ids_seen = set()
        for raw in repo_yaml._cargar_organizaciones_raw():
            for p in raw.get("plantas", []):
                for m in p.get("medidores", []) or []:
                    dev_id = m.get("dispositivo_id")
                    if dev_id and dev_id not in dev_ids_seen:
                        dev_ids_seen.add(dev_id)
                        session.add(
                            DeviceModel(
                                id=dev_id,
                                facility_id=None,
                                device_uid=dev_id,
                                name=m.get("nombre", f"Medidor {dev_id}"),
                            )
                        )
                for d in p.get("dispositivos_layout", []) or []:
                    dev_id = d.get("dispositivo_id") or d.get("device_id")
                    if dev_id and dev_id not in dev_ids_seen:
                        dev_ids_seen.add(dev_id)
                        session.add(
                            DeviceModel(
                                id=dev_id,
                                facility_id=None,
                                device_uid=dev_id,
                                name=f"Layout {dev_id}",
                            )
                        )
                for n in p.get("nodos_unifilar", []) or []:
                    dev_id = n.get("device_id")
                    if dev_id and dev_id not in dev_ids_seen:
                        dev_ids_seen.add(dev_id)
                        session.add(
                            DeviceModel(
                                id=dev_id,
                                facility_id=None,
                                device_uid=dev_id,
                                name=f"Activo {dev_id}",
                            )
                        )
        session.commit()
        yield session


def test_transformar_datos_yaml_extrae_entidades_validas():
    """Verifica que la transformación extraiga organizaciones y plantas desde data/."""
    organizaciones, plantas = transformar_datos_yaml(data_dir="tests/fixtures/data_sintetica")
    assert len(organizaciones) >= 1
    assert len(plantas) >= 1

    # Verificar que el agregado Organizacion sea válido
    org = organizaciones[0]
    assert org.id is not None
    assert org.nombre is not None

    # Verificar que el agregado Planta contenga sus zonas hijas
    planta = plantas[0]
    assert planta.id is not None
    assert planta.organizacion_id == org.id


def test_dry_run_no_modifica_bd(db_session: Session):
    """Verifica que el modo simulación (--dry-run) no escriba cambios en base de datos."""
    res = ejecutar_migracion(data_dir="tests/fixtures/data_sintetica", dry_run=True, forzar=False, session=db_session)
    assert res["guardados"] == 0

    # Precedencia estricta: dry_run=True con forzar=True no debe persistir
    res_conflicto = ejecutar_migracion(
        data_dir="tests/fixtures/data_sintetica", dry_run=True, forzar=True, session=db_session
    )
    assert res_conflicto["guardados"] == 0

    assert db_session.query(OrganizationModel).count() == 0
    assert db_session.query(FacilityModel).count() == 0


def test_migracion_idempotente_dos_corridas_sin_duplicados(db_session: Session):
    """Verifica que ejecutar el proceso ETL dos veces seguidas no duplique registros."""
    # Corrida 1
    res1 = ejecutar_migracion(data_dir="tests/fixtures/data_sintetica", dry_run=False, forzar=True, session=db_session)
    assert res1["guardados"] > 0
    total_orgs_1 = db_session.query(OrganizationModel).count()
    total_plantas_1 = db_session.query(FacilityModel).count()

    # Corrida 2 (idempotencia)
    res2 = ejecutar_migracion(data_dir="tests/fixtures/data_sintetica", dry_run=False, forzar=True, session=db_session)
    total_orgs_2 = db_session.query(OrganizationModel).count()
    total_plantas_2 = db_session.query(FacilityModel).count()

    assert total_orgs_1 == total_orgs_2
    assert total_plantas_1 == total_plantas_2
    assert res1["organizaciones"] == res2["organizaciones"]

    # Verificar que el flag de calibración en devices se sincronizó
    from src.infrastructure.sqlalchemy.models import DeviceModel

    trafo_2 = db_session.query(DeviceModel).filter(DeviceModel.id == "c91713f1-0621-4a33-9279-c5327a317d96").first()
    if trafo_2 and hasattr(trafo_2, "energia_desde_potencia_corregida"):
        assert trafo_2.energia_desde_potencia_corregida is True


def test_verificador_paridad_detecta_paridad_total(db_session: Session):
    """Verifica que tras la migración y el sembrado unifilar, la paridad matemática YAML ↔ MySQL sea 100% GREEN."""
    from scripts.seed_activos_unifilar_desde_yaml import sembrar_activos_unifilar
    from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository

    ejecutar_migracion(data_dir="tests/fixtures/data_sintetica", dry_run=False, forzar=True, session=db_session)
    sembrar_activos_unifilar(
        db_session, YamlOrganizacionesRepository(data_dir="tests/fixtures/data_sintetica"), dry_run=False
    )

    es_par, discrepancias = verificar_paridad(data_dir="tests/fixtures/data_sintetica", session=db_session)
    assert es_par is True
    assert len(discrepancias) == 0


def test_verificador_paridad_detecta_discrepancia_intencional(db_session: Session):
    """Verifica que si se altera un solo caracter en MySQL, el verificador detecte el fallo."""
    from scripts.seed_activos_unifilar_desde_yaml import sembrar_activos_unifilar
    from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository

    ejecutar_migracion(data_dir="tests/fixtures/data_sintetica", dry_run=False, forzar=True, session=db_session)
    sembrar_activos_unifilar(
        db_session, YamlOrganizacionesRepository(data_dir="tests/fixtures/data_sintetica"), dry_run=False
    )

    # Introducir discrepancia intencional
    primera_org = db_session.query(OrganizationModel).first()
    assert primera_org is not None
    primera_org.nombre = "Nombre Corrupto Test"
    db_session.commit()

    es_par, discrepancias = verificar_paridad(data_dir="tests/fixtures/data_sintetica", session=db_session)
    assert es_par is False
    assert any("nombre difiere" in d for d in discrepancias)
