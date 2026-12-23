"""tests/integration/test_superadmin_auditoria_y_fk_ti.py."""

from collections.abc import Generator
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import Settings, get_settings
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
from tests.helpers.esquema import crear_esquema


@pytest.fixture()
def entorno_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[tuple[Session, TestClient]]:
    db_file = tmp_path / "superadmin_audit.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    crear_esquema(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = SessionLocal()

    org = OrganizationModel(id="org-cliente-1", nombre="Cliente Uno", cuit="30-11111111-1")
    fac = FacilityModel(id="planta-cliente-1", organization_id="org-cliente-1", name="Planta Uno")
    dev = DeviceModel(
        id="dev-cliente-1",
        facility_id="planta-cliente-1",
        device_uid="AA:BB:CC:DD:EE:01",
        name="Medidor Principal",
    )
    db.add_all([org, fac, dev])
    db.commit()

    settings = Settings(TOPOLOGIA_BACKEND="mysql", AUTH_REQUIRED=True)
    monkeypatch.setattr("src.infrastructure.fastapi.auditoria_superadmin.get_settings", lambda: settings)
    monkeypatch.setattr("src.infrastructure.fastapi.planta_ownership.get_settings", lambda: settings)
    monkeypatch.setattr("src.infrastructure.fastapi.device_ownership.get_settings", lambda: settings)
    monkeypatch.setattr("src.infrastructure.fastapi.dependencies.get_settings", lambda: settings)
    monkeypatch.setattr("src.infrastructure.fastapi.routes.organizaciones_router.get_settings", lambda: settings)
    monkeypatch.setattr("src.infrastructure.fastapi.routes.dispositivos_router.get_settings", lambda: settings)
    monkeypatch.setattr("src.infrastructure.sqlalchemy.database.get_session_factory", lambda: SessionLocal)
    monkeypatch.setattr("src.infrastructure.fastapi.dependencies.get_session_factory", lambda: SessionLocal)
    monkeypatch.setattr("src.infrastructure.fastapi.auditoria_superadmin.get_session_factory", lambda: SessionLocal)

    app = create_app(settings=settings)
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_settings] = lambda: settings

    yield db, TestClient(app)

    db.close()
    engine.dispose()


def _claims_superadmin() -> dict:
    return {"sub": "superadmin-1", "email": "root@datamaq.com.ar", "rol": "superadmin"}


def _claims_admin_cliente() -> dict:
    return {"sub": "admin-1", "email": "admin@cliente.com", "rol": "admin", "org": "org-cliente-1"}


def test_superadmin_lectura_dispositivo_y_planta_registra_audit_log_con_org(
    entorno_sqlite: tuple[Session, TestClient],
) -> None:
    db, client = entorno_sqlite
    app = client.app
    app.dependency_overrides[get_usuario_actual] = _claims_superadmin  # type: ignore[attr-defined]

    resp_dev = client.get("/api/v1/dispositivos/dev-cliente-1")
    assert resp_dev.status_code == 200

    resp_plantas = client.get("/api/v1/plantas?organizacion_id=org-cliente-1")
    assert resp_plantas.status_code == 200

    logs = db.query(AuditLogModel).filter(AuditLogModel.accion == "LECTURA_SUPERADMIN_ORGANIZACION").all()
    assert len(logs) == 2
    assert all((log.metadatos or {}).get("organizacion_id") == "org-cliente-1" for log in logs)
    assert all(log.categoria == "SISTEMA" for log in logs)
    por_tipo = {log.recurso_tipo: log for log in logs}
    assert set(por_tipo.keys()) == {"dispositivo", "organizacion"}
    assert por_tipo["dispositivo"].recurso_id == "dev-cliente-1"
    assert por_tipo["organizacion"].recurso_id == "org-cliente-1"


def test_operador_no_genera_evento_lectura_superadmin(
    entorno_sqlite: tuple[Session, TestClient],
) -> None:
    db, client = entorno_sqlite
    db.add(
        UserModel(id="admin-1", username="admin-1", password_hash="x", role="admin", organization_id="org-cliente-1")
    )
    db.flush()
    db.add(UserFacilityAccessModel(user_id="admin-1", facility_id="planta-cliente-1"))
    db.commit()
    app = client.app
    app.dependency_overrides[get_usuario_actual] = _claims_admin_cliente  # type: ignore[attr-defined]

    resp = client.get("/api/v1/dispositivos/dev-cliente-1")
    assert resp.status_code == 200

    logs = db.query(AuditLogModel).filter(AuditLogModel.accion == "LECTURA_SUPERADMIN_ORGANIZACION").all()
    assert logs == []


def test_fk_auditoria_cambios_ti_restrict_impide_borrar_dispositivo(
    entorno_sqlite: tuple[Session, TestClient],
) -> None:
    db, _ = entorno_sqlite
    cambio = AuditoriaChangesTIModel(
        device_id="dev-cliente-1",
        tipo_cambio="CALIBRACION_TI",
        valor_anterior="100/5",
        valor_nuevo="200/5",
        motivo="Cambio de TI",
        usuario="root@datamaq.com.ar",
        timestamp=datetime.now(timezone.utc),
    )
    db.add(cambio)
    db.commit()

    dispositivo = db.get(DeviceModel, "dev-cliente-1")
    assert dispositivo is not None
    db.delete(dispositivo)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    assert db.query(AuditoriaChangesTIModel).filter_by(device_id="dev-cliente-1").count() == 1


def test_migracion_fk_auditoria_ti_restrict_upgrade_y_downgrade(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "mig_restrict.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "f2a3b4c5d6e7")

    engine = create_engine(f"sqlite:///{db_file}")
    fks_up = inspect(engine).get_foreign_keys("auditoria_cambios_ti")
    fk_dev_up = [fk for fk in fks_up if fk.get("referred_table") == "devices"]
    assert len(fk_dev_up) == 1
    assert fk_dev_up[0]["options"].get("ondelete") == "RESTRICT"
    engine.dispose()

    command.downgrade(cfg, "9a8b7c6d5e4f")
    engine = create_engine(f"sqlite:///{db_file}")
    fks_down = inspect(engine).get_foreign_keys("auditoria_cambios_ti")
    fk_dev_down = [fk for fk in fks_down if fk.get("referred_table") == "devices"]
    assert len(fk_dev_down) == 1
    assert fk_dev_down[0]["options"].get("ondelete") == "CASCADE"
    engine.dispose()
