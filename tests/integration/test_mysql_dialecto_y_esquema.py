"""tests/integration/test_mysql_dialecto_y_esquema.py — Suite de integración MySQL real en datamaq_ci (#387)."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from scripts.archivar_particiones_frias import archivar_particion
from scripts.mantenimiento_particiones import ejecutar_mantenimiento, obtener_info_particiones
from src.domain.telemetria.entities import AcumuladoEnergia
from src.domain.telemetria.value_objects import EnergiaActiva, EnergiaReactiva
from src.infrastructure.sqlalchemy.models import Base, DeviceModel, TelemetryInstantaneousModel
from src.infrastructure.sqlalchemy.models_auditoria import AuditoriaChangesTIModel
from src.infrastructure.sqlalchemy.models_automate import ProduccionAutomateModel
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
        id=None,
        energia_activa_neta=EnergiaActiva(10.5),
        energia_reactiva_neta=EnergiaReactiva(1.2),
        fuente="acc",
    )
    acc2 = AcumuladoEnergia(
        dispositivo_id=dev_id,
        registrado_en=ts,
        id=None,
        energia_activa_neta=EnergiaActiva(12.75),
        energia_reactiva_neta=EnergiaReactiva(1.5),
        fuente="energyio",
    )
    repo.guardar_energia(acc1)
    repo.guardar_energia(acc2)

    ultimo = repo.obtener_ultimo_acumulado(dev_id)
    assert ultimo is not None
    assert ultimo.energia_activa_neta == EnergiaActiva(12.75)

    # INSERT IGNORE: una lectura no prioritaria del mismo instante no pisa la guardada.
    repo.guardar_energia(acc1, prioritario=False)
    mysql_session.expire_all()
    ultimo = repo.obtener_ultimo_acumulado(dev_id)
    assert ultimo is not None
    assert (ultimo.energia_activa_neta, ultimo.fuente) == (EnergiaActiva(12.75), "energyio")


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
            id=None,
            energia_activa_neta=EnergiaActiva(25.0),
            fuente="energyio",
        )
    )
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

    if (
        mysql_session.execute(text("SELECT CONVERT_TZ(NOW(), 'UTC', 'America/Argentina/Buenos_Aires')")).scalar()
        is None
    ):
        pytest.skip(
            "Tablas de zona horaria de MySQL no cargadas (mysql_tzinfo_to_sql); omitiendo prueba de CONVERT_TZ (#387)."
        )

    por_dia = repo.listar_ultimos_acumulados_por_periodo(
        dev_id, desde=t0 - timedelta(days=1), granularidad="day", zona="America/Argentina/Buenos_Aires"
    )
    assert len(por_dia) == 1


@pytest.mark.mysql
def test_mysql_datetime_con_milisegundos(mysql_session: Session) -> None:
    """UtcDateTimeMs es DATETIME(3): dos flancos del mismo segundo no chocan en el UNIQUE (#289)."""
    mysql_session.add(DeviceModel(id="dev-mysql-ms-1", device_uid="11:22:33:44:55:05", name="MySQL ms"))
    mysql_session.flush()
    base = datetime(2026, 11, 2, 14, 0, 0, tzinfo=timezone.utc)
    for n, microsegundos in enumerate((123000, 456000), start=1):
        mysql_session.add(
            ProduccionAutomateModel(
                device_id="dev-mysql-ms-1",
                canal=1,
                t_utc=base.replace(microsecond=microsegundos),
                acumulado=n,
                fuente="vivo",
                recibido_en=base,
            )
        )
    mysql_session.commit()
    mysql_session.expire_all()

    filas = mysql_session.query(ProduccionAutomateModel).order_by(ProduccionAutomateModel.t_utc).all()
    assert [f.t_utc.microsecond for f in filas] == [123000, 456000]
    assert all(f.id >= 1 for f in filas)


@pytest.mark.mysql
def test_mysql_id_autoincremental_con_variante_sqlite(mysql_session: Session) -> None:
    mysql_session.add(DeviceModel(id="dev-mysql-aud-1", device_uid="11:22:33:44:55:03", name="MySQL Auditoria"))
    mysql_session.flush()
    fila = AuditoriaChangesTIModel(device_id="dev-mysql-aud-1", tipo_cambio="prueba")
    mysql_session.add(fila)
    mysql_session.flush()

    assert fila.id >= 1


@pytest.mark.mysql
def test_mysql_particiones_se_crean_reorganizan_y_archivan(mysql_session: Session, tmp_path: Path) -> None:
    """PARTITION BY RANGE de Alembic, REORGANIZE de mantenimiento y DROP PARTITION del archivo frío."""
    tabla = "telemetry_instantaneous"
    nombres = [p["name"] for p in obtener_info_particiones(mysql_session, tabla)]
    assert (nombres[0], nombres[-1]) == ("p_historico", "p_futuro")

    mysql_session.add(DeviceModel(id="dev-mysql-part-1", device_uid="11:22:33:44:55:04", name="MySQL Part"))
    mysql_session.flush()
    mysql_session.add(
        TelemetryInstantaneousModel(
            device_id="dev-mysql-part-1",
            recorded_at=datetime(2025, 6, 1, tzinfo=timezone.utc),
            es_dato_confiable=True,
        )
    )
    mysql_session.commit()
    engine = mysql_session.get_bind()

    resultado = ejecutar_mantenimiento(sessionmaker(bind=engine), aplicar=True, fecha_referencia=date(2026, 12, 1))
    assert resultado["ejecutado"] is True
    mysql_session.commit()
    assert "p_2027_01" in [p["name"] for p in obtener_info_particiones(mysql_session, tabla)]

    archivado = archivar_particion(mysql_session, tabla, "p_historico", tmp_path, aplicar=True)
    assert (archivado["filas"], archivado["ejecutado"]) == (1, True)
    assert "p_historico" not in [p["name"] for p in obtener_info_particiones(mysql_session, tabla)]
