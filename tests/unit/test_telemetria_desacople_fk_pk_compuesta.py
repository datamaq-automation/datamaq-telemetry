"""tests/unit/test_telemetria_desacople_fk_pk_compuesta.py

Pruebas para validar el desacople de la FK devices.id y la PK compuesta
PRIMARY KEY (id, recorded_at) en TelemetryInstantaneousModel (Issue #240, Etapa 2).
"""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.infrastructure.sqlalchemy.models import DeviceModel, TelemetryInstantaneousModel
from tests.helpers.esquema import crear_esquema


def test_insercion_y_navegacion_orm_con_pk_compuesta():
    """Valida que la clave primaria compuesta (id, recorded_at) y la navegación ORM

    bidireccional funcionen de forma transparente sin Foreign Key física en BD.
    """
    engine = create_engine("sqlite:///:memory:")
    crear_esquema(engine)
    session_factory = sessionmaker(bind=engine)
    session: Session = session_factory()

    now = datetime(2026, 11, 15, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Crear dispositivo
    device = DeviceModel(
        id="dev-test-240",
        device_uid="00:11:22:33:44:55",
        medidor_id=0,
        name="Medidor Cabecera",
    )
    session.add(device)
    session.commit()

    # 2. Insertar telemetría instantánea asociada al dispositivo
    reading = TelemetryInstantaneousModel(
        id=101,
        device_id="dev-test-240",
        recorded_at=now,
        voltage_r=Decimal("220.50"),
        current_r=Decimal("10.20"),
        total_active_power=Decimal("2249.10"),
    )
    session.add(reading)
    session.commit()

    # 3. Validar navegación desde TelemetryInstantaneousModel hacia DeviceModel
    session.expire_all()
    reading_db = session.get(TelemetryInstantaneousModel, (101, now))
    assert reading_db is not None
    assert reading_db.id == 101
    assert reading_db.recorded_at == now
    assert reading_db.device is not None
    assert reading_db.device.id == "dev-test-240"
    assert reading_db.device.name == "Medidor Cabecera"

    # 4. Validar navegación inversa desde DeviceModel hacia instantaneous_readings
    dev_db = session.get(DeviceModel, "dev-test-240")
    assert dev_db is not None
    assert len(dev_db.instantaneous_readings) == 1
    assert dev_db.instantaneous_readings[0].id == 101
    assert dev_db.instantaneous_readings[0].total_active_power == Decimal("2249.10")

    # 5. Validar inserción directa via relación en memoria
    now_2 = datetime(2026, 11, 15, 10, 1, 0, tzinfo=timezone.utc)
    reading_2 = TelemetryInstantaneousModel(
        id=102,
        recorded_at=now_2,
        voltage_r=Decimal("221.00"),
        device=dev_db,
    )
    session.add(reading_2)
    session.commit()

    session.expire_all()
    dev_reloaded = session.get(DeviceModel, "dev-test-240")
    assert dev_reloaded is not None
    assert len(dev_reloaded.instantaneous_readings) == 2
    ids = {r.id for r in dev_reloaded.instantaneous_readings}
    assert ids == {101, 102}

    # 6. Validar que la tabla no tiene Foreign Key física hacia devices
    fks = [fk for fk in TelemetryInstantaneousModel.__table__.foreign_keys if fk.column.table.name == "devices"]
    assert len(fks) == 0, "No debe existir ForeignKey física en el modelo hacia devices"

    # 7. Validar columnas que componen la PK
    pk_cols = [c.name for c in TelemetryInstantaneousModel.__table__.primary_key.columns]
    assert pk_cols == ["id", "recorded_at"]

    session.close()
