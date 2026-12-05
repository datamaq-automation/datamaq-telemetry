"""tests/unit/test_backfill_devices.py — Tests de migración Alembic y backfill seguro de devices."""

from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from alembic import command
from scripts.backfill_configuracion_dispositivos import backfill_dispositivos
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, OrganizationModel
from tests.helpers.esquema import crear_esquema

RAIZ = Path(__file__).resolve().parents[2]
ALEMBIC_INI = RAIZ / "alembic.ini"
REVISION_PREVIA = "d2e3f4a5b6c7"
REVISION_NUEVA = "632f085941af"

YAML_TEST = """organizaciones:
  - id: org-1
    nombre: Org 1
    plantas:
      - id: planta-1
        nombre: Planta 1
        medidores:
          - id: med-1
            device_uid: "D4:8C:49:F0:35:A8"
            medidor_id: 0
            dispositivo_id: "dev-1"
            fases_con_ti: "R,S"
            correccion_angular_fases: "R:-60,S:60"
            orden_fases: ["R", "S", "T"]
            invertido: false
          - id: med-2
            device_uid: "EC:C9:FF:B5:7F:20"
            medidor_id: 0
            dispositivo_id: "dev-2"
            fases_con_ti: "R,S"
            correccion_angular_fases: "R:-60,S:0"
            orden_fases: "S-R-T"
            invertido: true
          - id: med-3
            device_uid: "AA:BB:CC:DD:EE:01"
            medidor_id: 1
            dispositivo_id: "dev-3"
            fases_con_ti: "R,S,T"
            polaridad_ti:
              R: true
              S: false
              T: true
            offsets_angulares:
              R: 15.0
              S: -30.0
              T: 0.0
"""


def test_migracion_alembic_upgrade_y_downgrade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifica que la migración agregue las 4 columnas y downgrade las remueva limpiamente."""
    db_file = tmp_path / "test_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    cfg = Config(str(ALEMBIC_INI))

    # 1. Migrar hasta la revisión previa
    command.upgrade(cfg, REVISION_PREVIA)
    engine = create_engine(f"sqlite:///{db_file}")
    cols_previa = {c["name"] for c in inspect(engine).get_columns("devices")}
    assert "orden_fases" not in cols_previa
    assert "invertido" not in cols_previa
    assert "polaridad_ti" not in cols_previa
    assert "offsets_angulares" not in cols_previa

    # 2. Upgrade a la nueva revisión
    command.upgrade(cfg, REVISION_NUEVA)
    cols_nueva = {c["name"] for c in inspect(engine).get_columns("devices")}
    assert "orden_fases" in cols_nueva
    assert "invertido" in cols_nueva
    assert "polaridad_ti" in cols_nueva
    assert "offsets_angulares" in cols_nueva

    # 3. Downgrade a la revisión previa
    command.downgrade(cfg, REVISION_PREVIA)
    cols_downgrade = {c["name"] for c in inspect(engine).get_columns("devices")}
    assert "orden_fases" not in cols_downgrade
    assert "invertido" not in cols_downgrade
    assert "polaridad_ti" not in cols_downgrade
    assert "offsets_angulares" not in cols_downgrade


def test_backfill_puebla_columnas_correctamente_e_idempotente(tmp_path: Path) -> None:
    """Verifica dry-run, backfill real de JSON/Boolean y comportamiento idempotente."""
    yaml_file = tmp_path / "organizaciones.yml"
    yaml_file.write_text(YAML_TEST, encoding="utf-8")

    engine = create_engine("sqlite:///:memory:")
    crear_esquema(engine)

    with Session(engine) as session:
        org = OrganizationModel(id="org-1")
        planta = FacilityModel(id="planta-1", organization_id="org-1", name="Planta 1")
        session.add_all([org, planta])

        dev1 = DeviceModel(
            id="dev-1",
            device_uid="D4:8C:49:F0:35:A8",
            medidor_id=0,
            facility_id="planta-1",
            name="Medidor 1",
        )
        dev2 = DeviceModel(
            id="dev-2",
            device_uid="ECC9FFB57F20",  # Sin dos puntos para probar matching flexible
            medidor_id=0,
            facility_id="planta-1",
            name="Medidor 2",
        )
        dev3 = DeviceModel(
            id="dev-3",
            device_uid="AABBCCDDEE01",
            medidor_id=1,
            facility_id="planta-1",
            name="Medidor 3 (Pro15)",
        )
        session.add_all([dev1, dev2, dev3])
        session.commit()

        # 1. Probar Dry-run: no debe persistir cambios
        total, act, sin_c = backfill_dispositivos(session, yaml_file, dry_run=True)
        assert total == 3
        assert act == 3
        assert sin_c == 0

        session.expire_all()
        d1 = session.query(DeviceModel).filter_by(id="dev-1").one()
        assert d1.orden_fases is None
        assert d1.invertido is False

        # 2. Probar Ejecución Real
        total, act, sin_c = backfill_dispositivos(session, yaml_file, dry_run=False)
        assert total == 3
        assert act == 3
        assert sin_c == 0

        session.expire_all()
        d1 = session.query(DeviceModel).filter_by(id="dev-1").one()
        assert d1.id == "dev-1"
        assert d1.facility_id == "planta-1"
        assert d1.orden_fases == "R-S-T"
        assert d1.invertido is False
        assert d1.polaridad_ti == {"R": True, "S": True}
        assert d1.offsets_angulares == {"R": -60.0, "S": 60.0}

        d2 = session.query(DeviceModel).filter_by(id="dev-2").one()
        assert d2.id == "dev-2"
        assert d2.orden_fases == "S-R-T"
        assert d2.invertido is True
        assert d2.polaridad_ti == {"R": False, "S": False}
        assert d2.offsets_angulares == {"R": -60.0, "S": 0.0}

        d3 = session.query(DeviceModel).filter_by(id="dev-3").one()
        assert d3.id == "dev-3"
        assert d3.polaridad_ti == {"R": True, "S": False, "T": True}
        assert d3.offsets_angulares == {"R": 15.0, "S": -30.0, "T": 0.0}

        # 3. Probar Idempotencia: segunda pasada no debe alterar nada
        total2, act2, sin_c2 = backfill_dispositivos(session, yaml_file, dry_run=False)
        assert total2 == 3
        assert act2 == 0
        assert sin_c2 == 3


def test_backfill_yaml_inexistente(tmp_path: Path) -> None:
    """Verifica lectura defensiva ante archivo YAML inexistente."""
    engine = create_engine("sqlite:///:memory:")
    crear_esquema(engine)

    with Session(engine) as session:
        total, act, sin_c = backfill_dispositivos(session, tmp_path / "no_existe.yml")
        assert total == 0
        assert act == 0
        assert sin_c == 0
