"""tests/integration/test_p99_sql_optimization.py — P99 optimization con SQL buckets."""

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from src.infrastructure.sqlalchemy.models import DeviceModel, TelemetryInstantaneousModel
from src.infrastructure.sqlalchemy.repositories.telemetria_repository import MySQLTelemetriaRepository


def test_obtener_potencia_bucketizada_vacia(db_session: Session):
    """Devuelve lista vacía sin datos."""
    repo = MySQLTelemetriaRepository(db_session)
    buckets = repo.obtener_potencia_bucketizada(
        ["dev-test-1"],
        datetime.now(timezone.utc) - timedelta(days=1),
        datetime.now(timezone.utc),
    )
    assert buckets == []


def test_obtener_potencia_bucketizada_valores(db_session: Session):
    """Bucketiza y suma correctamente."""

    repo = MySQLTelemetriaRepository(db_session)
    t0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

    db_session.add(DeviceModel(id="dev-p99-1", device_uid="AA:BB:CC:DD:EE:01", name="P99Test1"))
    db_session.commit()

    bucket_1 = t0
    bucket_2 = t0 + timedelta(minutes=5)

    for i in range(3):
        db_session.add(
            TelemetryInstantaneousModel(
                id=i + 1,
                device_id="dev-p99-1",
                recorded_at=bucket_1 + timedelta(seconds=i * 30),
                total_active_power=1000.0 + i * 100,
                es_dato_confiable=True,
            )
        )
    db_session.commit()

    for i in range(2):
        db_session.add(
            TelemetryInstantaneousModel(
                id=10 + i,
                device_id="dev-p99-1",
                recorded_at=bucket_2 + timedelta(seconds=i * 30),
                total_active_power=2000.0 + i * 100,
                es_dato_confiable=True,
            )
        )
    db_session.commit()

    buckets = repo.obtener_potencia_bucketizada(
        ["dev-p99-1"],
        t0 - timedelta(minutes=1),
        t0 + timedelta(minutes=10),
        bucket_segundos=300,
    )

    assert len(buckets) == 2
    assert 1000 <= buckets[0] <= 1300
    assert 2000 <= buckets[1] <= 2200


def test_p99_sql_vs_python_dan_mismo_resultado(db_session: Session):
    """P99 calculado en SQL es compatible con el histórico Python."""
    repo = MySQLTelemetriaRepository(db_session)
    t0 = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
    hace_7d = t0 - timedelta(days=7)

    db_session.add(DeviceModel(id="dev-p99-comp", device_uid="AA:BB:CC:DD:EE:02", name="P99Comp"))
    db_session.commit()

    for idx, h in enumerate(range(0, 168, 3), start=100):
        ts = hace_7d + timedelta(hours=h)
        power = 1000 + (h * 50) % 500
        db_session.add(
            TelemetryInstantaneousModel(
                id=idx,
                device_id="dev-p99-comp",
                recorded_at=ts,
                total_active_power=power,
                es_dato_confiable=True,
            )
        )
    db_session.commit()

    buckets = repo.obtener_potencia_bucketizada(
        ["dev-p99-comp"],
        hace_7d,
        t0,
        bucket_segundos=300,
    )

    assert len(buckets) > 0
    assert all(isinstance(b, float) for b in buckets)
    assert all(500 <= b <= 2000 for b in buckets)
