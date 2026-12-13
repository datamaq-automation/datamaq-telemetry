"""tests/unit/test_sgc_acceso_por_puesta.py — Las rutas SGC por puesta_id respetan la planta de la puesta."""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.sgc.entities import PuestaEnServicio
from src.domain.sgc.value_objects import OrdenTrabajoSgc
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.routes.sgc_router import router as sgc_router
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.sgc_puestas_repository import MySQLPuestasEnServicioRepository
from tests.helpers.esquema import crear_esquema

PLANTAS_POR_ORG = {"org-a": "planta-a", "org-b": "planta-b"}

RUTAS = [
    ("get", "/api/v1/sgc/puestas/{id}", None),
    ("get", "/api/v1/sgc/puestas/{id}/acta", None),
    ("patch", "/api/v1/sgc/puestas/{id}/estado", {"estado_destino": "RELEVAMIENTO_IN_SITU"}),
    ("post", "/api/v1/sgc/puestas/{id}/calibracion-ti", {"ct_ratio": 100.0, "operador_responsable": "op"}),
    ("post", "/api/v1/sgc/puestas/{id}/validar-metrologia", {}),
]


class _AccesoPorOrganizacion:
    def resolver_planta_permitida(self, usuario_id, rol, organizacion_id, planta_id):
        if rol == "superadmin" or PLANTAS_POR_ORG.get(organizacion_id) == planta_id:
            return planta_id
        raise PlantaNoEncontradaError("planta ajena")


@pytest.fixture(autouse=True)
def _con_autenticacion():
    with patch("src.infrastructure.fastapi.planta_ownership.get_settings") as settings:
        settings.return_value.AUTH_REQUIRED = True
        yield


@pytest.fixture
def db() -> Session:
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    sesion = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    ahora = datetime(2026, 12, 11, tzinfo=timezone.utc)
    MySQLPuestasEnServicioRepository(sesion).guardar(
        PuestaEnServicio(
            puesta_id="PES-A",
            orden_trabajo=OrdenTrabajoSgc("OT-1", "planta-a", "dev-a", "tecnico", ahora),
            creada_en=ahora,
            actualizada_en=ahora,
        )
    )
    return sesion


def _cliente(db: Session, org: str | None, rol: str = "operador") -> TestClient:
    app = FastAPI()
    app.include_router(sgc_router)
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u-1", "rol": rol, "org": org}
    app.dependency_overrides[get_acceso_plantas_use_case] = _AccesoPorOrganizacion
    return TestClient(app)


@pytest.mark.parametrize("metodo,ruta,cuerpo", RUTAS)
def test_operador_de_otra_organizacion_recibe_404_y_no_modifica(db, metodo, ruta, cuerpo):
    antes = MySQLPuestasEnServicioRepository(db).obtener("PES-A")

    r = _cliente(db, "org-b").request(metodo, ruta.format(id="PES-A"), json=cuerpo)

    assert (r.status_code, r.json()) == (404, {"detail": "puesta_no_encontrada"})
    assert MySQLPuestasEnServicioRepository(db).obtener("PES-A") == antes


@pytest.mark.parametrize("metodo,ruta,cuerpo", RUTAS)
def test_puesta_inexistente_responde_igual_que_una_ajena(db, metodo, ruta, cuerpo):
    r = _cliente(db, "org-b").request(metodo, ruta.format(id="NO-EXISTE"), json=cuerpo)

    assert (r.status_code, r.json()) == (404, {"detail": "puesta_no_encontrada"})


@pytest.mark.parametrize("org,rol", [("org-a", "operador"), (None, "superadmin")])
def test_el_operador_de_la_planta_y_el_superadmin_acceden(db, org, rol):
    r = _cliente(db, org, rol).get("/api/v1/sgc/puestas/PES-A")

    assert r.status_code == 200
