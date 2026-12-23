"""tests/unit/test_sge_reporte_ejecutivo.py — Tests de Reporte Ejecutivo ISO 50001 JSON/PDF (#344)."""

import io
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pdfplumber
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.auth.entities import AccesoPlantaUsuario
from src.domain.sge.plan_accion import PlanAccionEnergetico
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import get_repositorio_telemetria, get_usuarios_repository
from src.infrastructure.fastapi.dependencies_sge import get_planes_accion_sge_repository
from src.infrastructure.fastapi.routes.sge_router import get_organizaciones_repository
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.planes_accion_sge_repository import MySQLPlanesAccionSgeRepository
from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository
from tests.helpers.esquema import crear_esquema

PLANTA_DURAX_ID = "22222222-2222-4222-8222-222222222221"
ORG_DURAX_ID = "11111111-1111-4111-8111-111111111111"
PLANTA_UPP_ID = "44444444-4444-4444-8444-444444444441"


def _crear_token(rol: str, organizacion_id: str = ORG_DURAX_ID) -> str:
    settings = get_settings()
    return JwtTokenService(settings.API_SECRET_KEY).generar(
        usuario_id=f"usr-sge-344-{rol}",
        usuario="sge@datamaq.com.ar",
        rol=rol,
        expira_en=datetime.now(timezone.utc) + timedelta(minutes=30),
        organizacion_id=organizacion_id,
    )


@pytest.fixture()
def client_reporte_sge():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    SessionLocal = sessionmaker(bind=engine)

    ahora = datetime.now(timezone.utc)
    with SessionLocal() as db:
        repo = MySQLPlanesAccionSgeRepository(db)
        repo.guardar(
            PlanAccionEnergetico(
                id="plan-rep-1",
                planta_id=PLANTA_DURAX_ID,
                organizacion_id=ORG_DURAX_ID,
                titulo="Reemplazo motor extrusora IE3",
                descripcion="Mejora de eficiencia motriz",
                meta_ahorro_kwh=15000.0,
                responsable="Ing. Energía",
                estado="VERIFICADO",
                ahorro_verificado_kwh=16200.0,
                creado_en=ahora,
                actualizado_en=ahora,
            )
        )

    app = create_app(get_settings())
    mock_users = MagicMock()
    mock_user = MagicMock(esta_activo=True, tokens_revocados_antes_de=None, sesiones_revocadas_antes_de=None)
    mock_users.buscar_por_id.return_value = mock_user
    mock_users.obtener_por_id.return_value = mock_user
    app.dependency_overrides[get_usuarios_repository] = lambda: mock_users

    repo_accesos = MagicMock()
    repo_accesos.listar_por_usuario.side_effect = lambda uid: (
        [AccesoPlantaUsuario(uid, planta) for planta in (PLANTA_DURAX_ID, PLANTA_UPP_ID)]
        if uid.endswith("-admin")
        else []
    )
    repo_yaml = YamlOrganizacionesRepository(data_dir="tests/fixtures/data_sintetica")
    app.dependency_overrides[get_organizaciones_repository] = lambda: repo_yaml
    app.dependency_overrides[get_acceso_plantas_use_case] = lambda: GestionarAccesoPlantasUseCase(
        repo_accesos, repo_yaml
    )

    def _override_db():
        with SessionLocal() as sesion:
            yield sesion

    def _override_repo():
        with SessionLocal() as sesion:
            yield MySQLPlanesAccionSgeRepository(sesion)

    def _override_telemetria():
        repo = MagicMock()
        repo.listar_ultimos_acumulados_por_periodo.return_value = []
        repo.listar_energias.return_value = []
        return repo

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_planes_accion_sge_repository] = _override_repo
    app.dependency_overrides[get_repositorio_telemetria] = _override_telemetria

    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def test_reporte_ejecutivo_json_integra_enb_cusum_y_planes_pdca(client_reporte_sge: TestClient):
    token = _crear_token("admin")
    res = client_reporte_sge.get(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/reporte-ejecutivo"
        "?formato=json&unidades_producidas=1000&horas_periodo=720&energia_real_kwh=45000",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["plantaId"] == PLANTA_DURAX_ID
    assert "ISO 50001" in data["norma"]
    assert isinstance(data["lineasBase"], list)
    assert len(data["lineasBase"]) >= 1
    assert data["ahorrosCusum"] is not None
    assert data["planesAccion"]["total"] == 1
    assert data["planesAccion"]["verificados"] == 1
    assert data["planesAccion"]["ahorroVerificadoTotalKwh"] == 16200.0


def test_reporte_ejecutivo_pdf_valido_y_legible_con_pdfplumber(client_reporte_sge: TestClient):
    token = _crear_token("invitado")
    res = client_reporte_sge.get(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/reporte-ejecutivo"
        "?formato=pdf&unidades_producidas=1000&horas_periodo=720&energia_real_kwh=45000",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/pdf")
    assert res.content.startswith(b"%PDF-")

    with pdfplumber.open(io.BytesIO(res.content)) as pdf:
        texto = "\n".join(p.extract_text() or "" for p in pdf.pages)
    assert "REPORTE EJECUTIVO ISO 50001" in texto
    assert "PLANES DE ACCION ENERGETICOS" in texto
    assert "Reemplazo motor extrusora IE3" in texto


def test_reporte_ejecutivo_planta_ajena_devuelve_404(client_reporte_sge: TestClient):
    token = _crear_token("admin")
    res = client_reporte_sge.get(
        f"/api/v1/sge/plantas/{PLANTA_UPP_ID}/reporte-ejecutivo?formato=json",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 404


def test_reporte_ejecutivo_sin_parametros_informa_huecos_sin_inventar_valores(client_reporte_sge: TestClient):
    token = _crear_token("admin")
    res = client_reporte_sge.get(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/reporte-ejecutivo?formato=json",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["enpiTipo"] == "sin_datos"
    assert data["enpiValor"] is None
    assert data["ahorrosCusum"] is not None
    assert data["ahorrosCusum"]["enpiTipo"] == "sin_datos"
    assert len(data["huecos"]) >= 1
    assert data["detalleTarifa"]


def test_reporte_ejecutivo_con_energia_real_cero_devuelve_422(client_reporte_sge: TestClient):
    token = _crear_token("admin")
    res = client_reporte_sge.get(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/reporte-ejecutivo"
        "?formato=json&unidades_producidas=1000&horas_periodo=720&energia_real_kwh=0",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 422, res.text
    assert "energia_real_kwh" in res.json()["detail"]


def test_cusum_con_energia_real_cero_devuelve_422(client_reporte_sge: TestClient):
    token = _crear_token("admin")
    res = client_reporte_sge.get(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/ahorros-cusum"
        "?unidades_producidas=1000&horas_periodo=720&energia_real_kwh=0",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 422, res.text
    assert "energia_real_kwh" in res.json()["detail"]
