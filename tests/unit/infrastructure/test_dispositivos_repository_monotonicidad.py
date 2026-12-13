"""tests/unit/infrastructure/test_dispositivos_repository_monotonicidad.py — Monotonicidad en repositorio (#203)."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress
from src.infrastructure.sqlalchemy.models import DeviceModel
from src.infrastructure.sqlalchemy.repositories.dispositivos_repository import (
    MySQLDispositivosRepository,
)


def _crear_device_model(
    *,
    id: str = "dev-001",
    estado: str = "ONLINE",
    last_seen_at: datetime | None = None,
) -> DeviceModel:
    return DeviceModel(
        id=id,
        facility_id="fac-001",
        device_uid="8C8C29005309",
        medidor_id=0,
        serial_number="SN-123",
        name="Medidor Cliente Gamma",
        model="Smart Pro15",
        estado=estado,
        last_seen_at=last_seen_at,
        esta_activo=True,
    )


def test_actualizar_heartbeat_no_reduce_last_seen_at():
    session = MagicMock()
    query = MagicMock()
    session.query.return_value = query
    repo = MySQLDispositivosRepository(session)

    t_reciente = datetime(2026, 11, 18, 6, 30, 0, tzinfo=timezone.utc)
    t_antiguo = datetime(2026, 11, 18, 4, 0, 0, tzinfo=timezone.utc)

    model = _crear_device_model(last_seen_at=t_reciente)
    query.filter.return_value.first.return_value = model

    repo.actualizar_heartbeat(
        dispositivo_id="dev-001",
        estado=EstadoDispositivo.ONLINE,
        visto_por_ultima_vez=t_antiguo,
    )

    assert model.last_seen_at == t_reciente
    session.commit.assert_called_once()


def test_guardar_no_reduce_last_seen_at():
    session = MagicMock()
    query = MagicMock()
    session.query.return_value = query
    repo = MySQLDispositivosRepository(session)

    t_reciente = datetime(2026, 11, 18, 6, 30, 0, tzinfo=timezone.utc)
    t_antiguo = datetime(2026, 11, 18, 4, 0, 0, tzinfo=timezone.utc)

    model = _crear_device_model(last_seen_at=t_reciente)
    query.filter.return_value.first.return_value = model

    disp = Dispositivo(
        id="dev-001",
        device_uid=MacAddress("8C8C29005309"),
        nombre="Medidor Cliente Gamma",
        estado=EstadoDispositivo.ONLINE,
        visto_por_ultima_vez=t_antiguo,
    )

    repo.guardar(disp)

    assert model.last_seen_at == t_reciente
    session.commit.assert_called_once()
