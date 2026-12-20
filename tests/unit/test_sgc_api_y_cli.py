"""tests/unit/test_sgc_api_y_cli.py — Tests unitarios para SGC-5: repo, API FastAPI y CLI (#337)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.sgc.calibracion_ti import ChecklistVerificacionSgc
from src.domain.sgc.entities import PuestaEnServicio
from src.domain.sgc.value_objects import EstadoPuestaEnServicio, OrdenTrabajoSgc
from src.infrastructure.cli.datamaq_cli import main as cli_main
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import get_dispositivos_repository, get_usuario_actual
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.fastapi.routes.sgc_router import router as sgc_router
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.sgc_puestas_repository import MySQLPuestasEnServicioRepository
from tests.helpers.esquema import crear_esquema


def _crear_sesion_sqlite() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    crear_esquema(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return factory()


def _crear_app_test(db: Session, rol: str = "operador", client_id: str | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(sgc_router)
    app.dependency_overrides[get_db_session] = lambda: db
    claims: dict[str, object] = {"sub": "u-1", "email": "tecnico@datamaq.com.ar", "rol": rol}
    if client_id is not None:
        claims["client_id"] = client_id
    app.dependency_overrides[get_usuario_actual] = lambda: claims
    app.dependency_overrides[resolver_planta_permitida] = lambda planta_id: planta_id
    app.dependency_overrides[get_acceso_plantas_use_case] = lambda: MagicMock()
    repo_dispositivos = MagicMock()
    repo_dispositivos.obtener_por_id.return_value = MagicMock(planta_id="planta-1")
    app.dependency_overrides[get_dispositivos_repository] = lambda: repo_dispositivos
    return TestClient(app)


class TestRepositorioSgcSQLite:
    def test_guardar_obtener_y_listar_round_trip(self) -> None:
        db = _crear_sesion_sqlite()
        repo = MySQLPuestasEnServicioRepository(db)
        ts = datetime(2026, 12, 7, 1, 0, tzinfo=timezone.utc)
        puesta = PuestaEnServicio(
            puesta_id="PES-REPO-1",
            orden_trabajo=OrdenTrabajoSgc(
                orden_trabajo_id="OT-REPO-1",
                planta_id="planta-1",
                dispositivo_id="dev-1",
                responsable="tecnico@datamaq.com.ar",
                fecha_programada=ts,
            ),
            checklist=ChecklistVerificacionSgc.checklist_base_ti(),
            creada_en=ts,
            actualizada_en=ts,
        )
        repo.guardar(puesta)
        obtenida = repo.obtener("PES-REPO-1")
        assert obtenida is not None
        entidad, sha = obtenida
        assert entidad.puesta_id == "PES-REPO-1"
        assert entidad.checklist is not None
        assert sha is None
        assert len(repo.listar_por_planta("planta-1")) == 1


class TestSgcFastAPIRouter:
    def test_flujo_completo_endpoints_y_acta_pdf_json(self) -> None:
        db = _crear_sesion_sqlite()
        client = _crear_app_test(db, rol="operador")

        r_create = client.post(
            "/api/v1/sgc/plantas/planta-1/puestas",
            json={
                "orden_trabajo_id": "OT-API-1",
                "dispositivo_id": "dev-api-1",
                "responsable": "tecnico@datamaq.com.ar",
                "fecha_programada": "2026-12-07T02:00:00Z",
            },
        )
        assert r_create.status_code == 201
        puesta_id = r_create.json()["puesta_id"]

        assert len(client.get("/api/v1/sgc/plantas/planta-1/puestas").json()) == 1
        assert client.get("/api/v1/sgc/puestas/no-existe").status_code == 404

        for estado in ("RELEVAMIENTO_IN_SITU", "CONEXIONADO_FISICO", "VALIDACION_METROLOGICA"):
            r_est = client.patch(f"/api/v1/sgc/puestas/{puesta_id}/estado", json={"estado_destino": estado})
            assert r_est.status_code == 200
            assert r_est.json()["estado"] == estado

        r_cal = client.post(
            f"/api/v1/sgc/puestas/{puesta_id}/calibracion-ti",
            json={"ct_ratio": 250.0, "operador_responsable": "tecnico@datamaq.com.ar"},
        )
        assert r_cal.status_code == 200
        assert r_cal.json()["calibracion_ti"]["ct_ratio"] == 250.0

        r_val = client.post(f"/api/v1/sgc/puestas/{puesta_id}/validar-metrologia", json={})
        assert r_val.status_code == 200
        assert r_val.json()["conforme"] is True

        # Un operador no puede homologar ni descargar el acta (solo superadmin)
        r_hom_op = client.patch(
            f"/api/v1/sgc/puestas/{puesta_id}/estado",
            json={"estado_destino": "HOMOLOGADA"},
        )
        assert r_hom_op.status_code == 403

        client_sa = _crear_app_test(db, rol="superadmin")

        # Checklist base tiene 4 ítems pendientes: intentar homologar como superadmin debe dar 409 Conflict
        r_hom_fail = client_sa.patch(
            f"/api/v1/sgc/puestas/{puesta_id}/estado",
            json={"estado_destino": "HOMOLOGADA"},
        )
        assert r_hom_fail.status_code == 409

        # Completamos checklist directamente en repo y homologamos como superadmin
        repo = MySQLPuestasEnServicioRepository(db)
        puesta_actual, _ = repo.obtener(puesta_id)  # type: ignore[misc]
        chk = puesta_actual.checklist
        assert chk is not None
        for item in chk.items:
            chk = chk.marcar_item(item.codigo, verificado=True, observacion="OK")
        repo.guardar(puesta_actual.actualizar_checklist(chk))

        r_hom_ok = client_sa.patch(
            f"/api/v1/sgc/puestas/{puesta_id}/estado",
            json={"estado_destino": "HOMOLOGADA"},
        )
        assert r_hom_ok.status_code == 200
        assert r_hom_ok.json()["sha256_acta"] is not None

        r_acta_json = client_sa.get(f"/api/v1/sgc/puestas/{puesta_id}/acta?formato=json")
        assert r_acta_json.status_code == 200
        assert r_acta_json.json()["estado"] == EstadoPuestaEnServicio.HOMOLOGADA.value

        r_acta_pdf = client_sa.get(f"/api/v1/sgc/puestas/{puesta_id}/acta?formato=pdf")
        assert r_acta_pdf.status_code == 200
        assert r_acta_pdf.content.startswith(b"%PDF-1.4")

    def test_rbac_bloquea_invitado_y_cliente_oauth(self) -> None:
        db = _crear_sesion_sqlite()
        with patch("src.infrastructure.fastapi.routes.sgc_router.get_settings") as mock_settings:
            mock_settings.return_value.AUTH_REQUIRED = True
            for client in (_crear_app_test(db, rol="invitado"), _crear_app_test(db, rol="operador", client_id="m2m")):
                r = client.post(
                    "/api/v1/sgc/plantas/planta-1/puestas",
                    json={
                        "orden_trabajo_id": "OT-1",
                        "dispositivo_id": "dev-1",
                        "responsable": "op@datamaq.com.ar",
                        "fecha_programada": "2026-12-07T02:00:00Z",
                    },
                )
                assert r.status_code == 403


class TestDatamaqCliSgc:
    def test_homologar_medidor_conforme_y_no_conforme(self, tmp_path: Path, capsys) -> None:
        code_ok = cli_main(["homologar-medidor", "AA:BB:CC:11:22:33", "--ct-ratio", "200"])
        out_ok = capsys.readouterr().out
        assert code_ok == 0
        assert "DIAGRAMA FASORIAL (AA:BB:CC:11:22:33)" in out_ok
        assert "Estado SGC: HOMOLOGADA" in out_ok

        lectura_mala = tmp_path / "lectura.json"
        lectura_mala.write_text(
            json.dumps({"R": {"v": 220.0, "i": 20.0, "p": -4000.0, "q": -500.0, "fp": -0.95}}),
            encoding="utf-8",
        )
        code_fail = cli_main(
            [
                "homologar-medidor",
                "AA:BB:CC:11:22:33",
                "--archivo-lectura",
                str(lectura_mala),
                "--json",
            ]
        )
        res_fail = json.loads(capsys.readouterr().out)
        assert code_fail == 2
        assert res_fail["conforme"] is False
        assert res_fail["estado"] == "RECHAZADA_NO_CONFORME"
        assert res_fail["no_conformidades"][0]["codigo"] == "NC-FASE-INVERTIDA-R"
