"""tests/integration/test_sgc_nc004_acceso_organizacion.py — Prueba de eficacia NC-2026-004 (SGC).

Verifica en integración real (FastAPI + JwtTokenService + GestionarAccesoPlantasUseCase +
MySQLPuestasEnServicioRepository sobre SQLite) que todas las rutas /api/v1/sgc con `puesta_id`
aíslan estrictamente por organización:
  a) El usuario de organización B recibe 403 o 404 en todas las rutas de una puesta de A,
     sin filtrar ningún dato de A en el cuerpo de la respuesta.
  b) El usuario de organización A accede a su puesta en todas las rutas.
  c) El superadmin accede a las puestas de ambas organizaciones.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.sgc.entities import PuestaEnServicio
from src.domain.sgc.value_objects import EstadoPuestaEnServicio, OrdenTrabajoSgc
from src.domain.telemetria.entities import Organizacion, Planta
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.auth_dependencies import (
    get_acceso_plantas_use_case,
    get_accesos_planta_repository,
    get_usuarios_repository,
    roles_de_acceso_global,
)
from src.infrastructure.fastapi.dependencies import get_dispositivos_repository, get_usuario_actual
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.models import DeviceModel, OrganizationModel, UserFacilityAccessModel, UserModel
from src.infrastructure.sqlalchemy.repositories.dispositivos_repository import MySQLDispositivosRepository
from src.infrastructure.sqlalchemy.repositories.sgc_puestas_repository import MySQLPuestasEnServicioRepository
from tests.helpers.esquema import crear_esquema

ORG_A = "org-nc004-alfa"
ORG_B = "org-nc004-beta"
PLANTA_A = "planta-nc004-a"
PLANTA_B = "planta-nc004-b"
DISP_A = "disp-nc004-a"
DISP_B = "disp-nc004-b"
PUESTA_A_ID = "puesta-nc004-a"
PUESTA_A_HOMOLOGADA_ID = "puesta-nc004-a-hom"
PUESTA_B_ID = "puesta-nc004-b"
OT_A = "OT-NC004-ALFA-999"
RESP_A = "responsable.alfa@empresa-a.example"


class _OrganizacionesPruebaRepo:
    """Repositorio declarativo con dos organizaciones A y B y una planta por cada una."""

    def __init__(self) -> None:
        self._orgs = {
            ORG_A: Organizacion(id=ORG_A, nombre="Empresa Alfa S.A."),
            ORG_B: Organizacion(id=ORG_B, nombre="Empresa Beta S.A."),
        }
        self._plantas = {
            PLANTA_A: Planta(id=PLANTA_A, organizacion_id=ORG_A, nombre="Planta Alfa"),
            PLANTA_B: Planta(id=PLANTA_B, organizacion_id=ORG_B, nombre="Planta Beta"),
        }

    def obtener_por_id(self, organizacion_id: str) -> Organizacion | None:
        return self._orgs.get(organizacion_id)

    def listar_organizaciones(self) -> list[Organizacion]:
        return list(self._orgs.values())

    def obtener_planta_por_id(self, planta_id: str) -> Planta | None:
        return self._plantas.get(planta_id)

    def listar_plantas(self, organizacion_id: str | None = None) -> list[Planta]:
        if organizacion_id is None:
            return list(self._plantas.values())
        return [p for p in self._plantas.values() if p.organizacion_id == organizacion_id]


def _token_jwt(usuario_id: str, usuario: str, rol: str, organizacion_id: str | None) -> str:
    settings = get_settings()
    svc = JwtTokenService(settings.API_SECRET_KEY)
    return svc.generar(
        usuario_id=usuario_id,
        usuario=usuario,
        expira_en=datetime.now(timezone.utc) + timedelta(minutes=60),
        rol=rol,
        organizacion_id=organizacion_id,
    )


def _crear_puesta_base(
    puesta_id: str,
    planta_id: str,
    disp_id: str,
    ot_id: str,
    responsable: str,
    *,
    homologada: bool = False,
) -> PuestaEnServicio:
    ahora = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    puesta = PuestaEnServicio(
        puesta_id=puesta_id,
        orden_trabajo=OrdenTrabajoSgc(ot_id, planta_id, disp_id, responsable, ahora),
        creada_en=ahora,
        actualizada_en=ahora,
    )
    if homologada:
        puesta = (
            puesta.avanzar_a(EstadoPuestaEnServicio.RELEVAMIENTO_IN_SITU, responsable)
            .avanzar_a(EstadoPuestaEnServicio.CONEXIONADO_FISICO, responsable)
            .avanzar_a(EstadoPuestaEnServicio.VALIDACION_METROLOGICA, responsable)
            .avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, responsable)
        )
    return puesta


@pytest.fixture
def entorno_nc004(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, Session]]:
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    get_settings.cache_clear()

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    crear_esquema(engine)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = session_factory()

    db.add_all(
        [
            OrganizationModel(id=ORG_A, nombre="Empresa Alfa S.A."),
            OrganizationModel(id=ORG_B, nombre="Empresa Beta S.A."),
            DeviceModel(id=DISP_A, device_uid="AA:AA:AA:AA:AA:01", name="Medidor Alfa"),
            DeviceModel(id=DISP_B, device_uid="BB:BB:BB:BB:BB:02", name="Medidor Beta"),
        ]
    )
    db.flush()
    db.add_all(
        [
            UserModel(
                id="usr-a",
                username="usuario_a",
                password_hash="x",
                role="operador",
                organization_id=ORG_A,
                is_active=True,
            ),
            UserModel(
                id="usr-b",
                username="usuario_b",
                password_hash="x",
                role="operador",
                organization_id=ORG_B,
                is_active=True,
            ),
            UserModel(
                id="usr-sa",
                username="superadmin",
                password_hash="x",
                role="superadmin",
                organization_id=None,
                is_active=True,
            ),
        ]
    )
    db.flush()
    db.add_all(
        [
            UserFacilityAccessModel(user_id="usr-a", facility_id=PLANTA_A),
            UserFacilityAccessModel(user_id="usr-b", facility_id=PLANTA_B),
        ]
    )
    db.commit()

    repo_sgc = MySQLPuestasEnServicioRepository(db)
    repo_sgc.guardar(_crear_puesta_base(PUESTA_A_ID, PLANTA_A, DISP_A, OT_A, RESP_A))
    repo_sgc.guardar(
        _crear_puesta_base(PUESTA_A_HOMOLOGADA_ID, PLANTA_A, DISP_A, f"{OT_A}-HOM", RESP_A, homologada=True)
    )
    repo_sgc.guardar(_crear_puesta_base(PUESTA_B_ID, PLANTA_B, DISP_B, "OT-BETA-001", "op@beta.example"))

    repo_orgs = _OrganizacionesPruebaRepo()
    app = create_app()

    def _override_db() -> Iterator[Session]:
        yield db

    def _override_acceso_plantas() -> GestionarAccesoPlantasUseCase:
        return GestionarAccesoPlantasUseCase(
            get_accesos_planta_repository(db),
            repo_orgs,  # type: ignore[arg-type]
            get_usuarios_repository(db),
            roles_de_acceso_global(get_settings().ROLES_ACCESO_GLOBAL_EXTRA),
        )

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_acceso_plantas_use_case] = _override_acceso_plantas
    app.dependency_overrides[get_dispositivos_repository] = lambda: MySQLDispositivosRepository(db)
    # Asegurar que no haya override previo sobre get_usuario_actual: JWT real
    app.dependency_overrides.pop(get_usuario_actual, None)

    try:
        with TestClient(app) as client:
            yield client, db
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
        db.close()
        engine.dispose()


RUTAS_CON_PUESTA_ID: list[tuple[str, str, dict[str, object] | None, str]] = [
    ("get", "/api/v1/sgc/puestas/{puesta_id}", None, PUESTA_A_ID),
    ("patch", "/api/v1/sgc/puestas/{puesta_id}/estado", {"estado_destino": "RELEVAMIENTO_IN_SITU"}, PUESTA_A_ID),
    (
        "post",
        "/api/v1/sgc/puestas/{puesta_id}/calibracion-ti",
        {"ct_ratio": 200.0, "operador_responsable": "b@beta.example"},
        PUESTA_A_ID,
    ),
    ("post", "/api/v1/sgc/puestas/{puesta_id}/validar-metrologia", {}, PUESTA_A_ID),
    ("get", "/api/v1/sgc/puestas/{puesta_id}/acta?formato=json", None, PUESTA_A_HOMOLOGADA_ID),
    ("get", "/api/v1/sgc/puestas/{puesta_id}/acta?formato=pdf", None, PUESTA_A_HOMOLOGADA_ID),
]


@pytest.mark.parametrize("metodo,ruta_tpl,cuerpo,puesta_id", RUTAS_CON_PUESTA_ID)
def test_a_usuario_b_recibe_403_o_404_y_sin_datos_de_a(
    entorno_nc004: tuple[TestClient, Session],
    metodo: str,
    ruta_tpl: str,
    cuerpo: dict[str, object] | None,
    puesta_id: str,
) -> None:
    client, db = entorno_nc004
    token_b = _token_jwt("usr-b", "usuario_b", "operador", ORG_B)
    ruta = ruta_tpl.format(puesta_id=puesta_id)
    headers = {"Authorization": f"Bearer {token_b}"}

    res = (
        getattr(client, metodo)(ruta, json=cuerpo, headers=headers)
        if cuerpo is not None
        else getattr(client, metodo)(ruta, headers=headers)
    )

    assert res.status_code in (403, 404), f"{metodo.upper()} {ruta} devolvió {res.status_code}: {res.text}"
    cuerpo_resp = res.text
    for dato_sensible_a in (ORG_A, PLANTA_A, DISP_A, PUESTA_A_ID, PUESTA_A_HOMOLOGADA_ID, OT_A, RESP_A):
        assert dato_sensible_a not in cuerpo_resp, f"Fuga de dato '{dato_sensible_a}' en {metodo.upper()} {ruta}"

    # Verificar que la puesta de A no fue mutada
    obtenida = MySQLPuestasEnServicioRepository(db).obtener(PUESTA_A_ID)
    assert obtenida is not None
    puesta_a, _ = obtenida
    assert puesta_a.estado == EstadoPuestaEnServicio.PLANIFICADA
    assert puesta_a.calibracion_ti is None


def test_b_usuario_a_accede_a_todas_las_rutas_de_su_puesta(entorno_nc004: tuple[TestClient, Session]) -> None:
    client, _ = entorno_nc004
    token_a = _token_jwt("usr-a", "usuario_a", "operador", ORG_A)
    headers = {"Authorization": f"Bearer {token_a}"}

    # 1. Lectura
    res_get = client.get(f"/api/v1/sgc/puestas/{PUESTA_A_ID}", headers=headers)
    assert res_get.status_code == 200, res_get.text
    assert res_get.json()["planta_id"] == PLANTA_A

    # 2. Escritura (/estado) hasta VALIDACION_METROLOGICA
    for destino in ("RELEVAMIENTO_IN_SITU", "CONEXIONADO_FISICO", "VALIDACION_METROLOGICA"):
        res_patch = client.patch(
            f"/api/v1/sgc/puestas/{PUESTA_A_ID}/estado",
            json={"estado_destino": destino},
            headers=headers,
        )
        assert res_patch.status_code == 200, res_patch.text

    # 3. Calibración TI
    res_cal = client.post(
        f"/api/v1/sgc/puestas/{PUESTA_A_ID}/calibracion-ti",
        json={"ct_ratio": 150.0, "operador_responsable": "a@alfa.example"},
        headers=headers,
    )
    assert res_cal.status_code == 200, res_cal.text

    # 4. Validación metrológica
    res_val = client.post(
        f"/api/v1/sgc/puestas/{PUESTA_A_ID}/validar-metrologia",
        json={},
        headers=headers,
    )
    assert res_val.status_code == 200, res_val.text
    assert res_val.json()["conforme"] is True

    # 5. Homologación + Acta (JSON y PDF)
    res_hom = client.patch(
        f"/api/v1/sgc/puestas/{PUESTA_A_ID}/estado",
        json={"estado_destino": "HOMOLOGADA"},
        headers=headers,
    )
    assert res_hom.status_code == 200, res_hom.text

    res_acta_json = client.get(f"/api/v1/sgc/puestas/{PUESTA_A_ID}/acta?formato=json", headers=headers)
    assert res_acta_json.status_code == 200, res_acta_json.text
    res_acta_pdf = client.get(f"/api/v1/sgc/puestas/{PUESTA_A_ID}/acta?formato=pdf", headers=headers)
    assert res_acta_pdf.status_code == 200, res_acta_pdf.text
    assert res_acta_pdf.content.startswith(b"%PDF-")


def test_c_superadmin_accede_a_ambas_organizaciones(entorno_nc004: tuple[TestClient, Session]) -> None:
    client, _ = entorno_nc004
    token_sa = _token_jwt("usr-sa", "superadmin", "superadmin", None)
    headers = {"Authorization": f"Bearer {token_sa}"}

    # Acceso completo a puesta de A (homologada) y lectura/operación en A y B
    for puesta_id, planta_esperada in ((PUESTA_A_ID, PLANTA_A), (PUESTA_B_ID, PLANTA_B)):
        assert client.get(f"/api/v1/sgc/puestas/{puesta_id}", headers=headers).json()["planta_id"] == planta_esperada

        for destino in ("RELEVAMIENTO_IN_SITU", "CONEXIONADO_FISICO", "VALIDACION_METROLOGICA"):
            res_patch = client.patch(
                f"/api/v1/sgc/puestas/{puesta_id}/estado",
                json={"estado_destino": destino},
                headers=headers,
            )
            assert res_patch.status_code == 200, res_patch.text

        res_cal = client.post(
            f"/api/v1/sgc/puestas/{puesta_id}/calibracion-ti",
            json={"ct_ratio": 100.0, "operador_responsable": "sa@datamaq.example"},
            headers=headers,
        )
        assert res_cal.status_code == 200, res_cal.text

        res_val = client.post(
            f"/api/v1/sgc/puestas/{puesta_id}/validar-metrologia",
            json={},
            headers=headers,
        )
        assert res_val.status_code == 200, res_val.text

        res_hom = client.patch(
            f"/api/v1/sgc/puestas/{puesta_id}/estado",
            json={"estado_destino": "HOMOLOGADA"},
            headers=headers,
        )
        assert res_hom.status_code == 200, res_hom.text

        res_acta = client.get(f"/api/v1/sgc/puestas/{puesta_id}/acta?formato=json", headers=headers)
        assert res_acta.status_code == 200, res_acta.text
