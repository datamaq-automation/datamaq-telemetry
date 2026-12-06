"""tests/unit/test_auditoria_configuracion_dispositivos.py — Pruebas de auditoría y servicio transaccional."""

import json
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from src.application.services.repositorio_configuracion_dispositivo import (
    ConfiguracionCalibracionDispositivo,
    RepositorioConfiguracionDispositivo,
)
from src.application.services.servicio_auditoria_configuracion import (
    actualizar_calibracion_dispositivo as actualizar_via_app,
)
from src.infrastructure.sqlalchemy.models import (
    AuditoriaConfiguracionDispositivoModel,
    DeviceModel,
    FacilityModel,
    OrganizationModel,
)
from src.infrastructure.sqlalchemy.services.servicio_auditoria_configuracion import (
    actualizar_calibracion_dispositivo,
)
from tests.helpers.esquema import crear_esquema

RAIZ = Path(__file__).resolve().parents[2]
ALEMBIC_INI = RAIZ / "alembic.ini"
REVISION_PREVIA = "632f085941af"
REVISION_AUDITORIA = "7a8b9c0d1e2f"


def test_migracion_alembic_auditoria_upgrade_y_downgrade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifica que la migración cree y destruya la tabla auditoria_configuracion_dispositivos limpiamente."""
    db_file = tmp_path / "test_migracion_auditoria.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    cfg = Config(str(ALEMBIC_INI))

    # 1. Migrar a la revisión previa (sin tabla de auditoría de calibración)
    command.upgrade(cfg, REVISION_PREVIA)
    engine = create_engine(f"sqlite:///{db_file}")
    tablas_previa = set(inspect(engine).get_table_names())
    assert "auditoria_configuracion_dispositivos" not in tablas_previa

    # 2. Upgrade a la revisión de auditoría
    command.upgrade(cfg, REVISION_AUDITORIA)
    inspector_nueva = inspect(engine)
    tablas_nueva = set(inspector_nueva.get_table_names())
    assert "auditoria_configuracion_dispositivos" in tablas_nueva

    cols = {c["name"] for c in inspector_nueva.get_columns("auditoria_configuracion_dispositivos")}
    columnas_esperadas = {
        "id",
        "dispositivo_id",
        "usuario_id",
        "campo_modificado",
        "valor_anterior",
        "valor_nuevo",
        "motivo",
        "creado_en",
    }
    assert columnas_esperadas <= cols

    indices = {idx["name"] for idx in inspector_nueva.get_indexes("auditoria_configuracion_dispositivos")}
    assert "idx_auditoria_cfg_disp_creado" in indices
    assert "idx_auditoria_cfg_campo" in indices

    # 3. Downgrade a la revisión previa
    command.downgrade(cfg, REVISION_PREVIA)
    tablas_downgrade = set(inspect(engine).get_table_names())
    assert "auditoria_configuracion_dispositivos" not in tablas_downgrade


@pytest.fixture
def db_session() -> Session:
    """Crea una base SQLite en memoria con el esquema actual para pruebas unitarias rápidas."""
    engine = create_engine("sqlite:///:memory:")
    crear_esquema(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()

    org = OrganizationModel(id="org-test")
    fac = FacilityModel(id="fac-test", organization_id="org-test", name="Planta Garín")
    dev = DeviceModel(
        id="dev-001",
        facility_id="fac-test",
        device_uid="A1:B2:C3:D4:E5:F6",
        medidor_id=0,
        name="Analizador General",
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


def test_actualizar_calibracion_escalares_y_json(db_session: Session) -> None:
    """Registra cambios escalares y JSON con serialización y justificación técnica."""
    campos_nuevos = {
        "orden_fases": "S-R-T",
        "invertido": True,
        "polaridad_ti": {"R": False, "S": True, "T": False},
        "offsets_angulares": {"R": 15.5, "S": -30.0, "T": 0.0},
    }
    motivo = "Reconfiguración por rotación de fases en acometida y compensación TI"

    dev_actualizado = actualizar_calibracion_dispositivo(
        db=db_session,
        dispositivo_id="dev-001",
        usuario_id="ing_bustamante",
        campos=campos_nuevos,
        motivo=motivo,
    )

    assert dev_actualizado.orden_fases == "S-R-T"
    assert dev_actualizado.invertido is True
    assert dev_actualizado.polaridad_ti == {"R": False, "S": True, "T": False}
    assert dev_actualizado.offsets_angulares == {"R": 15.5, "S": -30.0, "T": 0.0}

    registros = (
        db_session.query(AuditoriaConfiguracionDispositivoModel)
        .filter(AuditoriaConfiguracionDispositivoModel.dispositivo_id == "dev-001")
        .all()
    )
    assert len(registros) == 4

    mapeo = {r.campo_modificado: r for r in registros}

    reg_orden = mapeo["orden_fases"]
    assert reg_orden.valor_anterior == "R-S-T"
    assert reg_orden.valor_nuevo == "S-R-T"
    assert reg_orden.usuario_id == "ing_bustamante"
    assert reg_orden.motivo == motivo

    reg_inv = mapeo["invertido"]
    assert reg_inv.valor_anterior == "false"
    assert reg_inv.valor_nuevo == "true"

    reg_pol = mapeo["polaridad_ti"]
    assert json.loads(reg_pol.valor_anterior or "") == {"R": True, "S": True, "T": True}
    assert json.loads(reg_pol.valor_nuevo or "") == {"R": False, "S": True, "T": False}

    reg_off = mapeo["offsets_angulares"]
    assert json.loads(reg_off.valor_anterior or "") == {"R": 0.0, "S": 0.0, "T": 0.0}
    assert json.loads(reg_off.valor_nuevo or "") == {"R": 15.5, "S": -30.0, "T": 0.0}

    # Verificar relación bidireccional en el modelo DeviceModel
    assert len(dev_actualizado.auditoria_configuracion) == 4


def test_deteccion_diferencias_solo_audita_campos_que_cambian(db_session: Session) -> None:
    """No genera registros de auditoría si los valores enviados son idénticos a los actuales."""
    dev = db_session.query(DeviceModel).filter(DeviceModel.id == "dev-001").one()
    assert dev.orden_fases == "R-S-T"
    assert dev.invertido is False

    # orden_fases no cambia ("R-S-T"), invertido cambia a True
    campos = {
        "orden_fases": "R-S-T",
        "invertido": True,
    }
    actualizar_calibracion_dispositivo(
        db=db_session,
        dispositivo_id="dev-001",
        usuario_id="auditor_test",
        campos=campos,
        motivo="Cambio puntual de inversión",
    )

    registros = db_session.query(AuditoriaConfiguracionDispositivoModel).all()
    assert len(registros) == 1
    assert registros[0].campo_modificado == "invertido"
    assert registros[0].valor_nuevo == "true"

    # Enviar nuevamente los mismos valores exactos -> 0 registros adicionales
    actualizar_calibracion_dispositivo(
        db=db_session,
        dispositivo_id="dev-001",
        usuario_id="auditor_test",
        campos=campos,
        motivo="Reintento sin modificaciones reales",
    )
    assert db_session.query(AuditoriaConfiguracionDispositivoModel).count() == 1


def test_rechazo_ante_motivo_vacio_o_nulo(db_session: Session) -> None:
    """Exige justificación técnica obligatoria; rechaza nulo, vacío o espacios."""
    campos = {"orden_fases": "S-R-T"}

    with pytest.raises(ValueError, match="El motivo es obligatorio"):
        actualizar_calibracion_dispositivo(
            db=db_session,
            dispositivo_id="dev-001",
            usuario_id="u1",
            campos=campos,
            motivo="",
        )

    with pytest.raises(ValueError, match="El motivo es obligatorio"):
        actualizar_calibracion_dispositivo(
            db=db_session,
            dispositivo_id="dev-001",
            usuario_id="u1",
            campos=campos,
            motivo="   ",
        )

    # Verificar que el dispositivo no haya mutado ni se hayan insertado auditorías
    dev = db_session.query(DeviceModel).filter(DeviceModel.id == "dev-001").one()
    assert dev.orden_fases == "R-S-T"
    assert db_session.query(AuditoriaConfiguracionDispositivoModel).count() == 0


def test_rechazo_dispositivo_inexistente(db_session: Session) -> None:
    """Falla limpiamente con ValueError si el ID de dispositivo no existe."""
    with pytest.raises(ValueError, match="No se encontró el dispositivo"):
        actualizar_calibracion_dispositivo(
            db=db_session,
            dispositivo_id="no-existe",
            usuario_id="u1",
            campos={"invertido": True},
            motivo="Test fallo",
        )


def test_usuario_id_por_defecto_sistema(db_session: Session) -> None:
    """Si usuario_id es vacío o None, asigna 'SISTEMA' como identificador."""
    actualizar_calibracion_dispositivo(
        db=db_session,
        dispositivo_id="dev-001",
        usuario_id="",
        campos={"orden_fases": "R-T-S"},
        motivo="Ajuste automático de telemetría",
    )

    reg = db_session.query(AuditoriaConfiguracionDispositivoModel).one()
    assert reg.usuario_id == "SISTEMA"


def test_atomicidad_rollback_ante_fallo_de_persistencia(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """Garantiza rollback total: si falla la inserción de auditoría, el dispositivo no muta."""
    dev_antes = db_session.query(DeviceModel).filter(DeviceModel.id == "dev-001").one()
    assert dev_antes.orden_fases == "R-S-T"
    assert dev_antes.invertido is False

    # Simular fallo en db.flush() al persistir la auditoría
    def commit_fallido():
        raise RuntimeError("Fallo simulado de disco o red durante commit de auditoría")

    monkeypatch.setattr(db_session, "commit", commit_fallido)

    with pytest.raises(RuntimeError, match="Fallo simulado"):
        actualizar_calibracion_dispositivo(
            db=db_session,
            dispositivo_id="dev-001",
            usuario_id="admin",
            campos={"orden_fases": "T-S-R", "invertido": True},
            motivo="Calibración que debe fallar",
        )

    monkeypatch.undo()
    dev_despues = db_session.query(DeviceModel).filter(DeviceModel.id == "dev-001").one()
    assert dev_despues.orden_fases == "R-S-T"
    assert dev_despues.invertido is False
    assert db_session.query(AuditoriaConfiguracionDispositivoModel).count() == 0


def test_delegador_capa_aplicacion_ejecuta_correctamente(db_session: Session) -> None:
    """Valida que la función expuesta en src/application delegue transparentemente."""
    dev = actualizar_via_app(
        db=db_session,
        dispositivo_id="dev-001",
        usuario_id="ing_app",
        campos={"orden_fases": "S-R-T"},
        motivo="Modificación vía delegador de aplicación",
    )
    assert dev.orden_fases == "S-R-T"
    reg = db_session.query(AuditoriaConfiguracionDispositivoModel).one()
    assert reg.campo_modificado == "orden_fases"
    assert reg.usuario_id == "ing_app"


def test_invalidacion_cache_repositorio_en_actualizacion(db_session: Session) -> None:
    """Invalida la caché de calibración para que los hilos MQTT reciban los nuevos valores."""
    repo_cache = RepositorioConfiguracionDispositivo.get_instancia_global()
    config_vieja = ConfiguracionCalibracionDispositivo(orden_fases="R-S-T", invertido=False)
    repo_cache.fijar_configuracion("A1B2C3D4E5F6", config_vieja, medidor_id=0)

    # Verificar que la caché contiene el valor previo
    assert repo_cache.obtener_configuracion("A1B2C3D4E5F6", 0).orden_fases == "R-S-T"

    # Al actualizar, la caché para este equipo debe invalidarse
    actualizar_calibracion_dispositivo(
        db=db_session,
        dispositivo_id="dev-001",
        usuario_id="admin",
        campos={"orden_fases": "S-T-R"},
        motivo="Ajuste con invalidación de caché",
    )

    # Tras la invalidación, obtener_configuracion retorna la config por defecto / recargada
    # (porque el cargador no está seteado en la prueba unitaria)
    assert repo_cache.obtener_configuracion("A1B2C3D4E5F6", 0).orden_fases is None
