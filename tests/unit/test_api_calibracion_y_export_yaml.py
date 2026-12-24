"""tests/unit/test_api_calibracion_y_export_yaml.py — Pruebas de API de calibración y exportación de respaldo YAML."""

from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from scripts.exportar_organizaciones_yaml import exportar_organizaciones_yaml
from scripts.exportar_organizaciones_yaml import main as exportar_main
from src.application.services.repositorio_configuracion_dispositivo import (
    ConfiguracionCalibracionDispositivo,
    RepositorioConfiguracionDispositivo,
)
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.routes import dispositivos_router as router_mod
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.models import (
    AuditoriaConfiguracionDispositivoModel,
    DeviceModel,
    FacilityModel,
    OrganizationModel,
)
from tests.helpers.esquema import crear_esquema

DEV_ID = "dev-calib-123"
DEV_MAC = "AA:BB:CC:DD:EE:01"


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()

    org = OrganizationModel(id="org-test")
    fac = FacilityModel(id="fac-test", organization_id="org-test", name="Planta Central")
    dev = DeviceModel(
        id=DEV_ID,
        facility_id="fac-test",
        device_uid=DEV_MAC,
        name="Medidor Calibrable",
        orden_fases="R-S-T",
        invertido=False,
        polaridad_ti={"R": True, "S": True, "T": True},
        offsets_angulares={"R": 0.0, "S": 0.0, "T": 0.0},
    )
    session.add_all([org, fac, dev])
    session.commit()
    try:
        yield session
    finally:
        session.close()


def _crear_app(db: Session, claims: dict | None = None) -> FastAPI:
    app = FastAPI()
    app.include_router(router_mod.router)
    app.dependency_overrides[get_db_session] = lambda: db
    if claims is not None:
        app.dependency_overrides[get_usuario_actual] = lambda: claims
    return app


def test_calibracion_sin_token_responde_401(db_session: Session) -> None:
    app = _crear_app(db_session, claims=None)
    client = TestClient(app)
    response = client.patch(
        f"/api/v1/dispositivos/{DEV_ID}/calibracion",
        json={"orden_fases": "S-R-T", "motivo": "Reconfiguración obligatoria"},
    )
    assert response.status_code == 401


@pytest.mark.parametrize("rol", ["operador", "admin", "invitado"])
def test_calibracion_de_un_cliente_responde_403(db_session: Session, rol: str) -> None:
    app = _crear_app(db_session, claims={"id": "user-op", "sub": "user-op", "rol": rol})
    client = TestClient(app)
    response = client.patch(
        f"/api/v1/dispositivos/{DEV_ID}/calibracion",
        json={"orden_fases": "S-R-T", "motivo": "Reconfiguración no autorizada"},
    )
    assert response.status_code == 403


def test_calibracion_validacion_motivo_invalido_responde_422(db_session: Session) -> None:
    app = _crear_app(db_session, claims={"id": "admin-1", "sub": "admin-1", "rol": "superadmin"})
    client = TestClient(app)

    # Motivo ausente
    resp1 = client.patch(f"/api/v1/dispositivos/{DEV_ID}/calibracion", json={"orden_fases": "S-R-T"})
    assert resp1.status_code == 422

    # Motivo con menos de 5 caracteres
    resp2 = client.patch(
        f"/api/v1/dispositivos/{DEV_ID}/calibracion",
        json={"orden_fases": "S-R-T", "motivo": "abc"},
    )
    assert resp2.status_code == 422

    # Motivo solo espacios
    resp3 = client.patch(
        f"/api/v1/dispositivos/{DEV_ID}/calibracion",
        json={"orden_fases": "S-R-T", "motivo": "    "},
    )
    assert resp3.status_code == 422


def test_calibracion_validacion_orden_fases_invalido_responde_422(db_session: Session) -> None:
    app = _crear_app(db_session, claims={"id": "admin-1", "sub": "admin-1", "rol": "superadmin"})
    client = TestClient(app)
    response = client.patch(
        f"/api/v1/dispositivos/{DEV_ID}/calibracion",
        json={"orden_fases": "X-Y-Z", "motivo": "Permutación inválida"},
    )
    assert response.status_code == 422


def test_calibracion_superadmin_exitosa_200(db_session: Session) -> None:
    repo_cache = RepositorioConfiguracionDispositivo.get_instancia_global()
    repo_cache.fijar_configuracion("AABBCCDDEE01", ConfiguracionCalibracionDispositivo(orden_fases="R-S-T"))

    app = _crear_app(db_session, claims={"id": "admin-1", "sub": "admin-1", "rol": "superadmin"})
    client = TestClient(app)

    payload = {
        "orden_fases": "S-R-T",
        "invertido": True,
        "polaridad_ti": {"R": False, "S": True, "T": False},
        "offsets_angulares": {"R": 180.0, "S": -60.0, "T": 0.0},
        "ct_ratio": 20.0,
        "motivo": "Corrección técnica autorizada por ingeniero",
    }
    response = client.patch(f"/api/v1/dispositivos/{DEV_ID}/calibracion", json=payload)
    assert response.status_code == 200

    data = response.json()
    assert data["id"] == DEV_ID
    assert data["device_uid"] == DEV_MAC
    assert data["orden_fases"] == "S-R-T"
    assert data["invertido"] is True
    assert data["polaridad_ti"] == {"R": False, "S": True, "T": False}
    assert data["offsets_angulares"] == {"R": 180.0, "S": -60.0, "T": 0.0}
    assert float(data["ct_ratio"]) == 20.0

    # Verificar mutación en DB
    dev = db_session.query(DeviceModel).filter(DeviceModel.id == DEV_ID).one()
    assert dev.orden_fases == "S-R-T"
    assert dev.invertido is True
    assert dev.ct_ratio == Decimal("20.0")

    # Verificar inserción de auditoría
    auditorias = (
        db_session.query(AuditoriaConfiguracionDispositivoModel)
        .filter(AuditoriaConfiguracionDispositivoModel.dispositivo_id == DEV_ID)
        .all()
    )
    campos_auditados = {a.campo_modificado for a in auditorias}
    assert {"orden_fases", "invertido", "polaridad_ti", "offsets_angulares", "ct_ratio"} <= campos_auditados
    aud_ct = next(a for a in auditorias if a.campo_modificado == "ct_ratio")
    assert aud_ct.valor_anterior is None
    assert Decimal(aud_ct.valor_nuevo) == Decimal("20.0")

    # Verificar invalidación de caché
    cached = repo_cache.obtener_configuracion("AABBCCDDEE01", 0)
    assert cached.orden_fases is None


def test_calibracion_dispositivo_inexistente_responde_404(db_session: Session) -> None:
    app = _crear_app(db_session, claims={"id": "admin-1", "sub": "admin-1", "rol": "superadmin"})
    client = TestClient(app)
    response = client.patch(
        "/api/v1/dispositivos/no-existe-id/calibracion",
        json={"orden_fases": "S-R-T", "motivo": "Intento de calibración"},
    )
    assert response.status_code == 404


def test_exportar_organizaciones_yaml_dry_run(db_session: Session, tmp_path: Path) -> None:
    target_file = tmp_path / "organizaciones.yml"
    resultado = exportar_organizaciones_yaml(db_session, output_path=target_file, dry_run=True)
    assert not target_file.exists()
    assert "organizaciones" in resultado
    assert len(resultado["organizaciones"]) == 1
    planta = resultado["organizaciones"][0]["plantas"][0]
    medidor = planta["medidores"][0]
    assert medidor["dispositivo_id"] == DEV_ID
    assert medidor["orden_fases"] == "R-S-T"
    assert "ct_ratio" not in medidor or medidor.get("ct_ratio") is None


def test_exportar_organizaciones_yaml_escribe_archivo(db_session: Session, tmp_path: Path) -> None:
    target_file = tmp_path / "subdir" / "organizaciones.yml"
    resultado = exportar_organizaciones_yaml(db_session, output_path=target_file, dry_run=False)
    assert target_file.exists()
    with open(target_file, encoding="utf-8") as f:
        cargado = yaml.safe_load(f)
    assert cargado == resultado


def test_exportar_organizaciones_yaml_actualiza_archivo_existente(db_session: Session, tmp_path: Path) -> None:
    # Mutar el dispositivo en DB
    dev = db_session.query(DeviceModel).filter(DeviceModel.id == DEV_ID).one()
    dev.orden_fases = "T-S-R"
    dev.invertido = True
    dev.offsets_angulares = {"R": 60.0}
    dev.ct_ratio = Decimal("50.0")
    db_session.commit()

    target_file = tmp_path / "organizaciones.yml"
    contenido_inicial = {
        "organizaciones": [
            {
                "id": "org-test",
                "nombre": "Org Existente",
                "plantas": [
                    {
                        "id": "fac-test",
                        "nombre": "Planta Existente",
                        "medidores": [
                            {
                                "id": "meter-1",
                                "dispositivo_id": DEV_ID,
                                "orden_fases": "R-S-T",
                                "invertido": False,
                            }
                        ],
                    }
                ],
            }
        ]
    }
    with open(target_file, "w", encoding="utf-8") as f:
        yaml.dump(contenido_inicial, f)

    exportar_organizaciones_yaml(db_session, output_path=target_file, dry_run=False)

    with open(target_file, encoding="utf-8") as f:
        actualizado = yaml.safe_load(f)

    medidor = actualizado["organizaciones"][0]["plantas"][0]["medidores"][0]
    assert medidor["orden_fases"] == "T-S-R"
    assert medidor["invertido"] is True
    assert medidor["offsets_angulares"] == {"R": 60.0}
    assert medidor["ct_ratio"] == 50.0


def test_exportar_organizaciones_yaml_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, db_session: Session) -> None:
    target_file = str(tmp_path / "cli_output.yml")
    monkeypatch.setattr("sys.argv", ["exportar_organizaciones_yaml.py", "--output", target_file])
    monkeypatch.setattr("scripts.exportar_organizaciones_yaml.get_session_factory", lambda: lambda: db_session)

    exportar_main()
    assert Path(target_file).exists()


def test_cargador_sql_y_dominio_mapea_ct_ratio(db_session: Session) -> None:
    from src.infrastructure.sqlalchemy.repositories.configuracion_dispositivo_loader import crear_cargador_sql

    dev = db_session.query(DeviceModel).filter(DeviceModel.id == DEV_ID).one()
    dev.ct_ratio = Decimal("40.0")
    db_session.commit()

    cargador = crear_cargador_sql(lambda: db_session)
    cfg = cargador(DEV_MAC.replace(":", ""), 0)
    assert cfg is not None
    assert cfg.ct_ratio == Decimal("40.0")


def test_calibracion_sin_ct_ratio_reporta_none_sin_asumir_defecto(db_session: Session) -> None:
    dev = db_session.query(DeviceModel).filter(DeviceModel.id == DEV_ID).one()
    assert dev.ct_ratio is None

    app = _crear_app(db_session, claims={"id": "admin-1", "sub": "admin-1", "rol": "superadmin"})
    client = TestClient(app)

    resp = client.patch(
        f"/api/v1/dispositivos/{DEV_ID}/calibracion",
        json={"orden_fases": "R-T-S", "motivo": "Cambio sin tocar ct_ratio"},
    )
    assert resp.status_code == 200
    assert resp.json()["ct_ratio"] is None
    db_session.refresh(dev)
    assert dev.ct_ratio is None
