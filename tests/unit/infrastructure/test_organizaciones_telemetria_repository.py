"""tests/unit/infrastructure/test_organizaciones_telemetria_repository.py.

Tests para MySQLOrganizacionesTelemetriaRepository y conmutación de topología (#330).
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.telemetria.value_objects import TipoNodoUnifilar
from src.infrastructure.sqlalchemy.activos_unifilar_models import ActivoUnifilarModel
from src.infrastructure.sqlalchemy.models import (
    DeviceModel,
    FacilityModel,
    OrganizationModel,
)
from src.infrastructure.sqlalchemy.models_layout import (
    FacilityDeviceLayoutModel,
    FacilityZoneModel,
)
from src.infrastructure.sqlalchemy.repositories.organizaciones_telemetria_repository import (
    MySQLOrganizacionesTelemetriaRepository,
)
from tests.helpers.esquema import crear_esquema


@pytest.fixture
def sqlite_session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    crear_esquema(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()
    yield session
    session.close()


def test_organizaciones_telemetria_repository_crud(sqlite_session: Session) -> None:
    repo = MySQLOrganizacionesTelemetriaRepository(sqlite_session)

    # 1. Organizacion
    org_m = OrganizationModel(id="org-1", nombre="Acme Corp", cuit="30-11223344-5")
    sqlite_session.add(org_m)

    # 2. Facility
    fac_m = FacilityModel(
        id="fac-1",
        organization_id="org-1",
        name="Planta Pilar",
        address="Ruta 8 Km 60",
    )
    sqlite_session.add(fac_m)

    # 3. Zone
    zone_m = FacilityZoneModel(
        id="zone-1",
        facility_id="fac-1",
        nombre="Sector Hornos",
        posicion_x=10.0,
        posicion_y=20.0,
        ancho=100.0,
        alto=50.0,
    )
    sqlite_session.add(zone_m)

    # 4. Device & Device Layout
    dev_m = DeviceModel(
        id="dev-1",
        facility_id="fac-1",
        device_uid="AA:BB:CC:DD:EE:FF",
        tag_location="Horno 1",
        installation_type="trifasica",
        phases_with_ct="3",
        invertido=False,
        orden_fases="ABC",
    )
    sqlite_session.add(dev_m)

    layout_m = FacilityDeviceLayoutModel(
        id="lay-1",
        facility_id="fac-1",
        device_id="dev-1",
        zona_id="zone-1",
        posicion_x=15.0,
        posicion_y=25.0,
    )
    sqlite_session.add(layout_m)

    # 5. Activo Unifilar
    activo_m = ActivoUnifilarModel(
        id="act-1",
        planta_id="fac-1",
        nombre="TG-01",
        tipo="TGBT",
        tension_nominal_v=380.0,
        potencia_nominal_kw=500.0,
        posicion_x=5.0,
        posicion_y=10.0,
        ancho=80.0,
        alto=40.0,
        orden=1,
    )
    sqlite_session.add(activo_m)
    sqlite_session.commit()

    # Verificaciones
    org = repo.obtener_por_id("org-1")
    assert org is not None
    assert org.nombre == "Acme Corp"
    assert org.cuit == "30-11223344-5"

    orgs = repo.listar_organizaciones()
    assert len(orgs) == 1
    assert orgs[0].id == "org-1"

    planta = repo.obtener_planta_por_id("fac-1")
    assert planta is not None
    assert planta.nombre == "Planta Pilar"
    assert planta.slug == "planta-pilar"

    plantas = repo.listar_plantas("org-1")
    assert len(plantas) == 1
    assert plantas[0].id == "fac-1"

    zonas = repo.obtener_zonas_planta("fac-1")
    assert len(zonas) == 1
    assert zonas[0].nombre == "Sector Hornos"
    assert zonas[0].coordenadas.ancho_porcentaje == 100.0

    layouts = repo.obtener_dispositivos_layout("fac-1")
    assert len(layouts) == 1
    assert layouts[0].device_id == "dev-1"
    assert layouts[0].posicion.x_porcentaje == 15.0

    nodos = repo.obtener_nodos_unifilar("fac-1")
    assert len(nodos) == 1
    assert nodos[0].nombre == "TG-01"
    assert nodos[0].tipo == TipoNodoUnifilar.TGBT
    assert nodos[0].tension_nominal_v == 380.0
    assert nodos[0].coordenadas is not None
    assert nodos[0].coordenadas.x == 5.0

    instalacion = repo.obtener_instalacion_medidor("dev-1")
    assert instalacion is not None
    assert instalacion.tag_ubicacion == "Horno 1"
    assert instalacion.orden_fases == ["A", "B", "C"]


def test_health_ready_con_mysql_topologia(sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from src.infrastructure.fastapi.server import create_app
    from src.infrastructure.settings.config import Settings
    from src.infrastructure.sqlalchemy.database import get_db_session

    # Poblar organización y facility
    org_m = OrganizationModel(id="org-h", nombre="Salud Org", cuit="30-99887766-5")
    fac_m = FacilityModel(id="fac-h", organization_id="org-h", name="Planta Salud")
    sqlite_session.add_all([org_m, fac_m])
    sqlite_session.commit()

    monkeypatch.setattr(
        "src.infrastructure.fastapi.dependencies.get_settings",
        lambda: Settings(TOPOLOGIA_BACKEND="mysql", AUTH_REQUIRED=False),
    )
    monkeypatch.setattr(
        "src.infrastructure.fastapi.routes.system_router.get_settings",
        lambda: Settings(TOPOLOGIA_BACKEND="mysql", AUTH_REQUIRED=False),
    )
    monkeypatch.setattr(
        "src.infrastructure.sqlalchemy.database.get_session_factory",
        lambda: lambda: sqlite_session,
    )
    monkeypatch.setattr(
        "src.infrastructure.fastapi.routes.system_router.verificar_conexion_db",
        lambda: True,
    )
    monkeypatch.setattr(
        "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones",
        lambda: {"sincronizado": True},
    )

    from src.infrastructure.settings.config import get_settings

    app = create_app()
    app.dependency_overrides[get_db_session] = lambda: sqlite_session
    app.dependency_overrides[get_settings] = lambda: Settings(OBSERVABILITY_TOKEN="test-obs-repo")
    client = TestClient(app, headers={"X-Observability-Token": "test-obs-repo"})

    response = client.get("/health/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["datamaq_data"]["valido"] is True
    assert data["datamaq_data"]["plantas_totales"] >= 1
