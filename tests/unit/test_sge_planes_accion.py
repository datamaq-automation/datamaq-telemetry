"""tests/unit/test_sge_planes_accion.py — Tests de dominio, repositorio y API para PlanAccionEnergetico (#343)."""

from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.auth.entities import AccesoPlantaUsuario
from src.domain.sge.exceptions import (
    HitoPlanAccionNoEncontradoError,
    PlanAccionInvalidoError,
    TransicionPdcaInvalidaError,
)
from src.domain.sge.plan_accion import HitoPlanAccion, PlanAccionEnergetico
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import get_usuarios_repository
from src.infrastructure.fastapi.dependencies_sge import get_planes_accion_sge_repository
from src.infrastructure.fastapi.routes.sge_router import get_organizaciones_repository
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.repositories.planes_accion_sge_repository import MySQLPlanesAccionSgeRepository
from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository
from tests.helpers.esquema import crear_esquema

PLANTA_DURAX_ID = "22222222-2222-4222-8222-222222222221"
ORG_DURAX_ID = "11111111-1111-4111-8111-111111111111"
PLANTA_UPP_ID = "44444444-4444-4444-8444-444444444441"


def _crear_token(rol: str, organizacion_id: str = ORG_DURAX_ID) -> str:
    settings = get_settings()
    return JwtTokenService(settings.API_SECRET_KEY).generar(
        usuario_id=f"usr-sge-343-{rol}",
        usuario="sge@datamaq.com.ar",
        rol=rol,
        expira_en=datetime.now(timezone.utc) + timedelta(minutes=30),
        organizacion_id=organizacion_id,
    )


def _plan_base() -> PlanAccionEnergetico:
    ahora = datetime.now(timezone.utc)
    return PlanAccionEnergetico(
        id="plan-1",
        planta_id=PLANTA_DURAX_ID,
        organizacion_id=ORG_DURAX_ID,
        titulo="Reemplazo motores IE1 a IE3",
        descripcion="Línea de extrusión principal",
        meta_ahorro_kwh=12500.0,
        responsable="Jefe de Mantenimiento",
        fecha_inicio=date(2026, 12, 1),
        fecha_objetivo=date(2027, 3, 1),
        hitos=(HitoPlanAccion(id="h-1", titulo="Compra motores IE3"),),
        creado_en=ahora,
        actualizado_en=ahora,
    )


def test_dominio_ciclo_pdca_transiciones_validas_e_invalidas():
    ahora = datetime.now(timezone.utc)
    plan = _plan_base()
    assert plan.estado == "PROPUESTO"

    # PROPUESTO -> VERIFICADO directo no permitido
    with pytest.raises(TransicionPdcaInvalidaError):
        plan.transicionar_a("VERIFICADO", ahora)

    # PROPUESTO -> EN_EJECUCION -> VERIFICADO
    en_ejec = plan.transicionar_a("EN_EJECUCION", ahora)
    assert en_ejec.estado == "EN_EJECUCION"

    verificado = en_ejec.transicionar_a("VERIFICADO", ahora, ahorro_verificado_kwh=13100.0)
    assert verificado.estado == "VERIFICADO"
    assert verificado.ahorro_verificado_kwh == 13100.0

    # VERIFICADO es estado final
    with pytest.raises(TransicionPdcaInvalidaError):
        verificado.transicionar_a("EN_EJECUCION", ahora)


def test_dominio_validaciones_e_hitos():
    ahora = datetime.now(timezone.utc)
    with pytest.raises(PlanAccionInvalidoError):
        PlanAccionEnergetico(
            id="p",
            planta_id="f",
            organizacion_id="o",
            titulo="Plan",
            descripcion="",
            meta_ahorro_kwh=0.0,
            responsable="Resp",
            creado_en=ahora,
            actualizado_en=ahora,
        )

    plan = _plan_base()
    actualizado = plan.actualizar_hito("h-1", True, ahora)
    assert actualizado.hitos[0].completado is True
    assert actualizado.hitos[0].completado_en == ahora

    with pytest.raises(HitoPlanAccionNoEncontradoError):
        plan.actualizar_hito("inexistente", True, ahora)


def test_repositorio_sqlite_persiste_y_filtra_por_planta_y_estado():
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    with sessionmaker(bind=engine)() as db:
        repo = MySQLPlanesAccionSgeRepository(db)
        plan = _plan_base()
        repo.guardar(plan)

        rec = repo.obtener_por_id("plan-1")
        assert rec is not None
        assert rec.titulo == plan.titulo
        assert len(rec.hitos) == 1

        en_ejec = rec.transicionar_a("EN_EJECUCION", datetime.now(timezone.utc))
        repo.guardar(en_ejec)

        assert len(repo.listar_por_planta(PLANTA_DURAX_ID, estado="EN_EJECUCION")) == 1
        assert repo.listar_por_planta(PLANTA_DURAX_ID, estado="PROPUESTO") == []


@pytest.fixture()
def client_sge_planes():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    SessionLocal = sessionmaker(bind=engine)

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

    def _override_repo():
        with SessionLocal() as sesion:
            yield MySQLPlanesAccionSgeRepository(sesion)

    app.dependency_overrides[get_planes_accion_sge_repository] = _override_repo

    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def test_api_ciclo_completo_plan_accion_pdca_y_autorizacion(client_sge_planes: TestClient):
    token_admin = _crear_token("admin")
    headers = {"Authorization": f"Bearer {token_admin}"}

    # Crear plan (201)
    res_post = client_sge_planes.post(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/planes-accion",
        headers=headers,
        json={
            "titulo": "Corrección factor de potencia",
            "descripcion": "Banco automático 150 kVAr",
            "metaAhorroKwh": 8400.0,
            "responsable": "Ing. Energía",
            "hitos": [{"titulo": "Medición inicial"}],
        },
    )
    assert res_post.status_code == 201, res_post.text
    plan = res_post.json()
    assert plan["estado"] == "PROPUESTO"
    plan_id = plan["id"]
    hito_id = plan["hitos"][0]["id"]

    # Completar hito
    res_hito = client_sge_planes.patch(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/planes-accion/{plan_id}/hitos/{hito_id}",
        headers=headers,
        json={"completado": True},
    )
    assert res_hito.status_code == 200
    assert res_hito.json()["hitos"][0]["completado"] is True

    # Transición inválida PROPUESTO -> VERIFICADO devuelve 422
    res_inv = client_sge_planes.patch(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/planes-accion/{plan_id}/estado",
        headers=headers,
        json={"estado": "VERIFICADO"},
    )
    assert res_inv.status_code == 422

    # Transición válida PROPUESTO -> EN_EJECUCION -> VERIFICADO
    assert (
        client_sge_planes.patch(
            f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/planes-accion/{plan_id}/estado",
            headers=headers,
            json={"estado": "EN_EJECUCION"},
        ).status_code
        == 200
    )
    res_ver = client_sge_planes.patch(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/planes-accion/{plan_id}/estado",
        headers=headers,
        json={"estado": "VERIFICADO", "ahorroVerificadoKwh": 9100.0},
    )
    assert res_ver.status_code == 200
    assert res_ver.json()["estado"] == "VERIFICADO"
    assert res_ver.json()["ahorroVerificadoKwh"] == 9100.0

    # Listar por planta filtrando por estado
    res_list = client_sge_planes.get(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/planes-accion?estado=VERIFICADO",
        headers=headers,
    )
    assert res_list.status_code == 200
    assert len(res_list.json()) == 1

    # Planta ajena devuelve 404
    res_ajena = client_sge_planes.get(f"/api/v1/sge/plantas/{PLANTA_UPP_ID}/planes-accion", headers=headers)
    assert res_ajena.status_code == 404

    # Rol invitado no puede crear (403)
    token_inv = _crear_token("invitado")
    res_inv_post = client_sge_planes.post(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/planes-accion",
        headers={"Authorization": f"Bearer {token_inv}"},
        json={"titulo": "X", "metaAhorroKwh": 100.0, "responsable": "Y"},
    )
    assert res_inv_post.status_code == 403

    # Rol desconocido o nuevo no puede crear (403)
    token_nuevo = _crear_token("rol_nuevo")
    res_nuevo_post = client_sge_planes.post(
        f"/api/v1/sge/plantas/{PLANTA_DURAX_ID}/planes-accion",
        headers={"Authorization": f"Bearer {token_nuevo}"},
        json={"titulo": "X", "metaAhorroKwh": 100.0, "responsable": "Y"},
    )
    assert res_nuevo_post.status_code == 403
