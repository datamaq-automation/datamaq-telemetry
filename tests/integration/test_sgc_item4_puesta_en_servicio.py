"""tests/integration/test_sgc_item4_puesta_en_servicio.py — Cobertura de puntos 3a-3d (Ítem 4, #269)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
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
from src.infrastructure.sqlalchemy.models import (
    AuditLogModel,
    AuditoriaChangesTIModel,
    DeviceModel,
    FacilityModel,
    OrganizationModel,
    UserFacilityAccessModel,
    UserModel,
)
from src.infrastructure.sqlalchemy.repositories.dispositivos_repository import MySQLDispositivosRepository
from src.infrastructure.sqlalchemy.repositories.sgc_puestas_repository import MySQLPuestasEnServicioRepository
from tests.helpers.esquema import crear_esquema

ORG_ID = "org-item4"
PLANTA_ID = "planta-item4"
DISP_ID = "disp-item4"


class _OrgRepo:
    def obtener_por_id(self, organizacion_id: str) -> Organizacion | None:
        return Organizacion(id=ORG_ID, nombre="Planta Item4") if organizacion_id == ORG_ID else None

    def listar_organizaciones(self) -> list[Organizacion]:
        return [Organizacion(id=ORG_ID, nombre="Planta Item4")]

    def obtener_planta_por_id(self, planta_id: str) -> Planta | None:
        return Planta(id=PLANTA_ID, organizacion_id=ORG_ID, nombre="Planta Item4") if planta_id == PLANTA_ID else None

    def listar_plantas(self, organizacion_id: str | None = None) -> list[Planta]:
        return [Planta(id=PLANTA_ID, organizacion_id=ORG_ID, nombre="Planta Item4")]


def _token(usuario_id: str, usuario: str, rol: str, org_id: str | None) -> str:
    return JwtTokenService(get_settings().API_SECRET_KEY).generar(
        usuario_id=usuario_id,
        usuario=usuario,
        expira_en=datetime.now(timezone.utc) + timedelta(minutes=60),
        rol=rol,
        organizacion_id=org_id,
    )


@pytest.fixture
def entorno_item4(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, Session]]:
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    get_settings.cache_clear()

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    crear_esquema(engine)
    db = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    db.add_all(
        [
            OrganizationModel(id=ORG_ID, nombre="Planta Item4"),
        ]
    )
    db.flush()
    db.add(FacilityModel(id=PLANTA_ID, organization_id=ORG_ID, name="Planta Item4"))
    db.flush()
    db.add(DeviceModel(id=DISP_ID, device_uid="11:22:33:44:55:66", name="Medidor Item4", facility_id=PLANTA_ID))
    db.flush()
    db.add_all(
        [
            UserModel(
                id="usr-op",
                username="operador_item4",
                password_hash="x",
                role="operador",
                organization_id=ORG_ID,
                is_active=True,
            ),
            UserModel(
                id="usr-sa",
                username="sa_item4",
                password_hash="x",
                role="superadmin",
                organization_id=None,
                is_active=True,
            ),
        ]
    )
    db.flush()
    db.add(UserFacilityAccessModel(user_id="usr-op", facility_id=PLANTA_ID))
    db.commit()

    repo_orgs = _OrgRepo()
    app = create_app()

    def _override_db() -> Iterator[Session]:
        yield db

    def _override_acceso() -> GestionarAccesoPlantasUseCase:
        return GestionarAccesoPlantasUseCase(
            get_accesos_planta_repository(db),
            repo_orgs,  # type: ignore[arg-type]
            get_usuarios_repository(db),
            roles_de_acceso_global(get_settings().ROLES_ACCESO_GLOBAL_EXTRA),
        )

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_acceso_plantas_use_case] = _override_acceso
    app.dependency_overrides[get_dispositivos_repository] = lambda: MySQLDispositivosRepository(db)
    app.dependency_overrides.pop(get_usuario_actual, None)

    try:
        with TestClient(app) as client:
            yield client, db
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
        db.close()
        engine.dispose()


def test_sgc_item4_nc_auditoria_traza_superadmin_y_orden_cambio(entorno_item4: tuple[TestClient, Session]) -> None:
    client, db = entorno_item4
    h_op = {"Authorization": f"Bearer {_token('usr-op', 'operador_item4', 'operador', ORG_ID)}"}
    h_sa = {"Authorization": f"Bearer {_token('usr-sa', 'sa_item4', 'superadmin', None)}"}

    # Crear puesta como superadmin y avanzar hasta VALIDACION_METROLOGICA
    res_create = client.post(
        f"/api/v1/sgc/plantas/{PLANTA_ID}/puestas",
        headers=h_sa,
        json={
            "orden_trabajo_id": "OT-ITEM4-1",
            "dispositivo_id": DISP_ID,
            "responsable": "operador_item4",
            "fecha_programada": "2026-12-20T12:00:00Z",
        },
    )
    assert res_create.status_code == 201, res_create.text
    puesta_id = res_create.json()["puesta_id"]

    for destino in ("RELEVAMIENTO_IN_SITU", "CONEXIONADO_FISICO", "VALIDACION_METROLOGICA"):
        assert (
            client.patch(
                f"/api/v1/sgc/puestas/{puesta_id}/estado",
                headers=h_sa,
                json={"estado_destino": destino},
            ).status_code
            == 200
        )

    # 3b: Registrar calibración TI y verificar traza en auditoria_cambios_ti
    res_cal1 = client.post(
        f"/api/v1/sgc/puestas/{puesta_id}/calibracion-ti",
        headers=h_sa,
        json={"ct_ratio": 100.0, "operador_responsable": "operador_item4"},
    )
    assert res_cal1.status_code == 200, res_cal1.text
    trazas = db.scalars(select(AuditoriaChangesTIModel).where(AuditoriaChangesTIModel.device_id == DISP_ID)).all()
    assert len(trazas) == 1
    assert trazas[0].tipo_cambio == "CALIBRACION_TI_SGC"

    # Generar NC metrológica abierta (potencia negativa en fase R)
    res_val_nc = client.post(
        f"/api/v1/sgc/puestas/{puesta_id}/validar-metrologia",
        headers=h_sa,
        json={"fase_r": {"tension_v": 220.0, "corriente_a": 10.0, "potencia_activa_w": -2000.0}},
    )
    assert res_val_nc.status_code == 200, res_val_nc.text
    ncs_abiertas = [nc for nc in res_val_nc.json()["puesta"]["no_conformidades"] if not nc["resuelta"]]
    assert len(ncs_abiertas) >= 1
    codigo_nc = ncs_abiertas[0]["codigo"]

    # 3a: Operador no puede resolver NC (403); superadmin sí y deja registro en audit_logs
    res_nc_op = client.post(
        f"/api/v1/sgc/puestas/{puesta_id}/no-conformidades/resolver",
        headers=h_op,
        json={"codigo": codigo_nc, "observacion": "Intento operador"},
    )
    assert res_nc_op.status_code == 403

    res_nc_sa = client.post(
        f"/api/v1/sgc/puestas/{puesta_id}/no-conformidades/resolver",
        headers=h_sa,
        json={"codigo": codigo_nc, "observacion": "Pinza invertida corregida en campo"},
    )
    assert res_nc_sa.status_code == 200, res_nc_sa.text
    assert any(nc["codigo"] == codigo_nc and nc["resuelta"] for nc in res_nc_sa.json()["no_conformidades"])

    logs_nc = db.scalars(select(AuditLogModel).where(AuditLogModel.accion == "SGC_NC_RESUELTA")).all()
    assert len(logs_nc) == 1
    assert logs_nc[0].recurso_id == puesta_id
    assert logs_nc[0].categoria == "SGC"

    # 3c: Homologar y emitir acta solo superadmin (operador recibe 403)
    assert (
        client.patch(
            f"/api/v1/sgc/puestas/{puesta_id}/estado",
            headers=h_op,
            json={"estado_destino": "HOMOLOGADA"},
        ).status_code
        == 403
    )

    # Resolver restantes si hubiera más de una NC
    for nc in res_nc_sa.json()["no_conformidades"]:
        if not nc["resuelta"]:
            assert (
                client.post(
                    f"/api/v1/sgc/puestas/{puesta_id}/no-conformidades/resolver",
                    headers=h_sa,
                    json={"codigo": nc["codigo"], "observacion": "Corregida"},
                ).status_code
                == 200
            )

    # Completar checklist obligatorio antes de homologar
    repo_sgc = MySQLPuestasEnServicioRepository(db)
    puesta_actual, _ = repo_sgc.obtener(puesta_id)  # type: ignore[misc]
    chk = puesta_actual.checklist
    assert chk is not None
    for item in chk.items:
        chk = chk.marcar_item(item.codigo, verificado=True, observacion="OK")
    repo_sgc.guardar(puesta_actual.actualizar_checklist(chk))

    assert (
        client.patch(
            f"/api/v1/sgc/puestas/{puesta_id}/estado",
            headers=h_sa,
            json={"estado_destino": "HOMOLOGADA"},
        ).status_code
        == 200
    )
    assert client.get(f"/api/v1/sgc/puestas/{puesta_id}/acta?formato=json", headers=h_op).status_code == 403
    assert client.get(f"/api/v1/sgc/puestas/{puesta_id}/acta?formato=json", headers=h_sa).status_code == 200

    # 3d: Tras homologar, texto libre en orden_cambio_id debe fallar (422); orden real creada permite cambio y conserva versión anterior
    res_texto_libre = client.post(
        f"/api/v1/sgc/puestas/{puesta_id}/calibracion-ti",
        headers=h_sa,
        json={"ct_ratio": 200.0, "operador_responsable": "sa_item4", "orden_cambio_id": "OC-INVENTADA"},
    )
    assert res_texto_libre.status_code == 422, res_texto_libre.text

    res_oc = client.post(
        f"/api/v1/sgc/plantas/{PLANTA_ID}/ordenes-cambio",
        headers=h_sa,
        json={"dispositivo_id": DISP_ID, "motivo": "Reemplazo de transformador de corriente"},
    )
    assert res_oc.status_code == 201, res_oc.text
    oc_id = res_oc.json()["id"]

    res_cal2 = client.post(
        f"/api/v1/sgc/puestas/{puesta_id}/calibracion-ti",
        headers=h_sa,
        json={"ct_ratio": 200.0, "operador_responsable": "sa_item4", "orden_cambio_id": oc_id},
    )
    assert res_cal2.status_code == 200, res_cal2.text
    body_cal2 = res_cal2.json()
    assert body_cal2["calibracion_ti"]["ct_ratio"] == 200.0
    assert len(body_cal2["calibraciones_anteriores"]) == 1
    assert body_cal2["calibraciones_anteriores"][0]["ct_ratio"] == 100.0
