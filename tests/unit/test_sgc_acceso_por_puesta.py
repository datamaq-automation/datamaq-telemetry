"""tests/unit/test_sgc_acceso_por_puesta.py — Las rutas SGC por puesta_id respetan la planta de la puesta."""

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.sgc.entities import PuestaEnServicio
from src.domain.sgc.value_objects import OrdenTrabajoSgc
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.routes.sgc_router import router as sgc_router
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.sgc_puestas_repository import MySQLPuestasEnServicioRepository
from tests.helpers.esquema import crear_esquema

ALTA = {
    "orden_trabajo_id": "OT-2",
    "dispositivo_id": "dev-a",
    "responsable": "tecnico",
    "fecha_programada": "2026-12-20T12:00:00Z",
}
RUTAS = [
    ("get", "/api/v1/sgc/plantas/planta-a/puestas", None),
    ("post", "/api/v1/sgc/plantas/planta-a/puestas", ALTA),
    ("post", "/api/v1/sgc/plantas/planta-a/ordenes-cambio", {"dispositivo_id": "dev-a", "motivo": "Cambio"}),
    ("get", "/api/v1/sgc/puestas/{id}", None),
    ("get", "/api/v1/sgc/puestas/{id}/acta", None),
    ("patch", "/api/v1/sgc/puestas/{id}/estado", {"estado_destino": "RELEVAMIENTO_IN_SITU"}),
    ("post", "/api/v1/sgc/puestas/{id}/calibracion-ti", {"ct_ratio": 100.0, "operador_responsable": "op"}),
    ("post", "/api/v1/sgc/puestas/{id}/validar-metrologia", {}),
    ("post", "/api/v1/sgc/puestas/{id}/no-conformidades/resolver", {"codigo": "NC", "observacion": "Hecho"}),
]


class _AccesoATodo:
    """El usuario tiene acceso a la planta: lo que decide es el rol."""

    def resolver_planta_permitida(self, usuario_id, rol, organizacion_id, planta_id):
        return planta_id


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


def _cliente(db: Session, rol: str, **claims: object) -> TestClient:
    app = FastAPI()
    app.include_router(sgc_router)
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u-1", "rol": rol, "org": "org-a", **claims}
    app.dependency_overrides[get_acceso_plantas_use_case] = _AccesoATodo
    return TestClient(app)


@pytest.mark.parametrize("claims", [{"rol": "operador"}, {"rol": "admin"}, {"rol": "superadmin", "client_id": "oauth"}])
@pytest.mark.parametrize("metodo,ruta,cuerpo", RUTAS)
def test_con_acceso_a_la_planta_pero_sin_ser_superadmin_recibe_403(db, metodo, ruta, cuerpo, claims):
    """La puesta en servicio la libera DataMaq (#327). Una puesta inexistente responde igual."""
    antes = MySQLPuestasEnServicioRepository(db).obtener("PES-A")

    for puesta_id in ("PES-A", "NO-EXISTE"):
        r = _cliente(db, **claims).request(metodo, ruta.format(id=puesta_id), json=cuerpo)
        assert (r.status_code, r.json()) == (403, {"detail": "forbidden"})

    assert MySQLPuestasEnServicioRepository(db).obtener("PES-A") == antes


def test_la_lista_de_rutas_esta_completa():
    assert {(m.lower(), r.path) for r in sgc_router.routes for m in r.methods} == {
        (metodo, ruta.replace("planta-a", "{planta_id}").replace("{id}", "{puesta_id}")) for metodo, ruta, _ in RUTAS
    }


@pytest.mark.parametrize("metodo,ruta,cuerpo", [r for r in RUTAS if "{id}" in r[1]])
def test_para_el_superadmin_una_puesta_inexistente_da_404(db, metodo, ruta, cuerpo):
    r = _cliente(db, "superadmin").request(metodo, ruta.format(id="NO-EXISTE"), json=cuerpo)

    assert (r.status_code, r.json()) == (404, {"detail": "puesta_no_encontrada"})


def test_el_superadmin_accede(db):
    assert _cliente(db, "superadmin").get("/api/v1/sgc/puestas/PES-A").status_code == 200
    assert len(_cliente(db, "superadmin").get("/api/v1/sgc/plantas/planta-a/puestas").json()) == 1
