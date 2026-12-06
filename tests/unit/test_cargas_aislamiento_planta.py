"""tests/unit/test_cargas_aislamiento_planta.py — #110: las cargas por id (ruta, query o cuerpo) respetan la planta asignada.

Un operador con filas en `user_facility_access` solo para planta-a1 no puede leer, escribir ni
dar de alta cargas o campañas de planta-a2, aunque sea de su misma organización. La verificación
es la de `device_ownership.py` (`verificar_propiedad_dispositivo` / `VerificadorPropiedadDispositivo`),
sin mecanismo nuevo. Los casos de cargas usan un caso de uso mockeado; el aislamiento se prueba
sobre el acceso real de dispositivos (SQLite en memoria).
"""

from collections.abc import Callable, Iterator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.auth.entities import AccesoPlantaUsuario
from src.domain.telemetria.entities import Planta
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import (
    get_caracterizacion_use_case,
    get_cargas_use_case,
    get_usuario_actual,
)
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, OrganizationModel
from tests.helpers.esquema import crear_esquema

# carga_id -> dispositivo_id (cada dispositivo vive en una planta)
CARGA_DE_DISPOSITIVO = {"c-a1": "dev-a1", "c-a2": "dev-a2"}
OPERADOR_A1 = {"sub": "u-a1", "rol": "operador", "org": "org-a"}


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    session = sessionmaker(bind=engine)()
    session.add(OrganizationModel(id="org-a"))
    for planta in ("a1", "a2"):
        session.add(FacilityModel(id=f"planta-{planta}", organization_id="org-a", name=f"Planta {planta}"))
        session.add(
            DeviceModel(id=f"dev-{planta}", facility_id=f"planta-{planta}", device_uid=f"AABBCCDDEE0{planta[-1]}")
        )
    session.commit()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def cliente(db: Session, monkeypatch) -> Callable[[dict], tuple[TestClient, MagicMock]]:
    monkeypatch.setattr(
        "src.infrastructure.fastapi.device_ownership.get_settings", lambda: MagicMock(AUTH_REQUIRED=True)
    )
    monkeypatch.setattr(
        "src.infrastructure.fastapi.device_ownership._resolver_organizacion_planta",
        lambda planta_id: {"planta-a1": "org-a", "planta-a2": "org-a"}.get(planta_id or ""),
    )

    plantas_fixture = [
        Planta(id="planta-a1", organizacion_id="org-a", nombre="Planta A1"),
        Planta(id="planta-a2", organizacion_id="org-a", nombre="Planta A2"),
    ]
    repo_org_mock = MagicMock()
    repo_org_mock.listar_plantas.side_effect = lambda org=None: [
        p for p in plantas_fixture if org is None or p.organizacion_id == org
    ]
    repo_org_mock.obtener_planta_por_id.side_effect = lambda pid: next(
        (p for p in plantas_fixture if p.id == pid), None
    )
    # El operador de estos tests tiene fila SOLO para planta-a1.
    repo_accesos = MagicMock(
        listar_por_usuario=lambda uid: [AccesoPlantaUsuario(usuario_id=uid, planta_id="planta-a1")]
    )
    acceso = GestionarAccesoPlantasUseCase(repo_accesos, repo_org_mock)

    cargas = MagicMock()
    cargas.obtener_carga.side_effect = lambda carga_id: MagicMock(dispositivo_id=CARGA_DE_DISPOSITIVO[carga_id])
    caracterizacion = MagicMock()

    def _crear(claims: dict) -> tuple[TestClient, MagicMock]:
        app = create_app()
        app.dependency_overrides[get_db_session] = lambda: db
        app.dependency_overrides[get_usuario_actual] = lambda: claims
        app.dependency_overrides[get_acceso_plantas_use_case] = lambda: acceso
        app.dependency_overrides[get_cargas_use_case] = lambda: cargas
        app.dependency_overrides[get_caracterizacion_use_case] = lambda: caracterizacion
        return TestClient(app, raise_server_exceptions=False), cargas

    return _crear


def test_operador_no_lee_carga_de_otra_planta_por_ruta(cliente):
    client, cargas = cliente(OPERADOR_A1)
    response = client.get("/api/v1/cargas/c-a2")
    assert response.status_code == 404
    assert response.json()["detail"] == "dispositivo_no_encontrado"
    cargas.obtener_carga.assert_called_once_with("c-a2")  # la búsqueda corre, la respuesta no


def test_operador_lee_carga_de_su_planta(cliente):
    client, cargas = cliente(OPERADOR_A1)
    assert client.get("/api/v1/cargas/c-a1").status_code != 404
    cargas.obtener_carga.assert_any_call("c-a1")


def test_operador_no_modifica_carga_de_otra_planta_por_ruta(cliente):
    client, cargas = cliente(OPERADOR_A1)
    response = client.patch("/api/v1/cargas/c-a2", json={"nombre": "x"})
    assert response.status_code == 404
    cargas.actualizar_carga.assert_not_called()


def test_operador_no_da_de_alta_carga_en_dispositivo_de_otra_planta_por_cuerpo(cliente):
    client, cargas = cliente(OPERADOR_A1)
    response = client.post("/api/v1/cargas", json={"nombre": "n", "dispositivo_id": "dev-a2"})
    assert response.status_code == 404
    cargas.registrar_carga.assert_not_called()


def test_operador_da_de_alta_carga_en_su_planta(cliente):
    client, cargas = cliente(OPERADOR_A1)
    client.post("/api/v1/cargas", json={"nombre": "n", "dispositivo_id": "dev-a1"})
    cargas.registrar_carga.assert_called_once()


def test_operador_no_lista_cargas_de_dispositivo_de_otra_planta_por_query(cliente):
    client, cargas = cliente(OPERADOR_A1)
    response = client.get("/api/v1/cargas", params={"device_id": "dev-a2"})
    assert response.status_code == 404
    cargas.listar_cargas.assert_not_called()


def test_operador_no_abre_campana_sobre_carga_de_otra_planta_por_cuerpo(cliente):
    client, _ = cliente(OPERADOR_A1)
    response = client.post(
        "/api/v1/cargas/campanas/activas",
        json={"dispositivo_id": "dev-a1", "duracion_segundos": 60, "carga_id": "c-a2"},
    )
    assert response.status_code == 404
