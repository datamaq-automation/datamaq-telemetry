"""tests/integration/test_mysql_dialecto_y_esquema.py — Suite de integración MySQL real en datamaq_ci (#387)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy.orm import Session

from src.domain.telemetria.entities import AcumuladoEnergia
from src.infrastructure.sqlalchemy.models import Base, DeviceModel, TelemetryInstantaneousModel
from src.infrastructure.sqlalchemy.repositories.telemetria_repository import MySQLTelemetriaRepository


@pytest.mark.mysql
def test_mysql_compare_metadata_sin_diferencias(mysql_session: Session) -> None:
    """Verifica que el esquema de Alembic en datamaq_ci coincide con Base.metadata."""
    conn = mysql_session.connection()
    ctx = MigrationContext.configure(conn)
    diffs = compare_metadata(ctx, Base.metadata)
    assert diffs == [], f"Deriva de esquema detectada en MySQL: {diffs}"


@pytest.mark.mysql
def test_mysql_upsert_energia_idempotente(mysql_session: Session) -> None:
    """Ejercita mysql_insert(...).on_duplicate_key_update en MySQL real."""
    dev_id = "dev-mysql-upsert-1"
    mysql_session.add(DeviceModel(id=dev_id, device_uid="11:22:33:44:55:01", name="MySQL Upsert"))
    mysql_session.flush()

    repo = MySQLTelemetriaRepository(mysql_session)
    ts = datetime(2026, 11, 1, 12, 0, 0, tzinfo=timezone.utc)
    acc1 = AcumuladoEnergia(
        dispositivo_id=dev_id,
        registrado_en=ts,
        energia_activa_kwh=Decimal("10.500"),
        energia_reactiva_kvarh=Decimal("1.200"),
        fuente="mqtt",
    )
    acc2 = AcumuladoEnergia(
        dispositivo_id=dev_id,
        registrado_en=ts,
        energia_activa_kwh=Decimal("12.750"),
        energia_reactiva_kvarh=Decimal("1.500"),
        fuente="mqtt",
    )
    repo.guardar_energia(acc1)
    repo.guardar_energia(acc2)

    ultimo = repo.obtener_ultimo_acumulado(dev_id)
    assert ultimo is not None
    assert ultimo.energia_activa_kwh == Decimal("12.750")


@pytest.mark.mysql
def test_mysql_convert_tz_y_bucketizacion_unix_timestamp(mysql_session: Session) -> None:
    """Ejercita CONVERT_TZ y FLOOR(UNIX_TIMESTAMP(...)) en MySQL real."""
    dev_id = "dev-mysql-tz-1"
    mysql_session.add(DeviceModel(id=dev_id, device_uid="11:22:33:44:55:02", name="MySQL TZ"))
    mysql_session.flush()

    repo = MySQLTelemetriaRepository(mysql_session)
    t0 = datetime(2026, 11, 2, 14, 0, 0, 123000, tzinfo=timezone.utc)
    repo.guardar_energia(
        AcumuladoEnergia(
            dispositivo_id=dev_id,
            registrado_en=t0,
            energia_activa_kwh=Decimal("25.000"),
            energia_reactiva_kvarh=Decimal("2.000"),
            fuente="mqtt",
        )
    )
    por_dia = repo.listar_ultimos_acumulados_por_periodo(
        dev_id, desde=t0 - timedelta(days=1), granularidad="day", zona="America/Argentina/Buenos_Aires"
    )
    assert len(por_dia) == 1

    mysql_session.add(
        TelemetryInstantaneousModel(
            device_id=dev_id, recorded_at=t0, total_active_power=Decimal("1500.00"), es_dato_confiable=True
        )
    )
    mysql_session.flush()

    buckets = repo.obtener_potencia_bucketizada(
        [dev_id], t0 - timedelta(minutes=5), t0 + timedelta(minutes=5), bucket_segundos=300
    )
    assert buckets == [1500.0]

    # Verificar precisión fsp=3 de UtcDateTime
    fila = mysql_session.query(TelemetryInstantaneousModel).filter_by(device_id=dev_id).one()
    assert fila.recorded_at.microsecond == 123000
