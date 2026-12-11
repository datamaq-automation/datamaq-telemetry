"""tests/unit/test_consumo_mqtt_router.py — Tests del endpoint GET /api/v1/telemetria/consumo-mqtt (#93)."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from src.application.dtos.consumo_mqtt_dto import ConsumoMqttHoraDTO, ConsumoMqttResponseDTO
from src.infrastructure.fastapi.dependencies import (
    get_consumo_mqtt_use_case,
    get_usuario_actual,
    requiere_rol_superadmin,
)
from src.infrastructure.fastapi.server import create_app

HORA_1 = datetime(2026, 10, 29, 10, 0, tzinfo=timezone.utc)
HORA_2 = datetime(2026, 10, 29, 11, 0, tzinfo=timezone.utc)


@pytest.fixture
def mock_use_case():
    uc = MagicMock()
    uc.ejecutar.return_value = ConsumoMqttResponseDTO(
        device_uid="ECC9FF005306",
        desde=HORA_1,
        hasta=datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc),
        total_mensajes=3,
        total_bytes_payload=180,
        horas=[
            ConsumoMqttHoraDTO(hora=HORA_1, mensajes=2, bytes_payload=150),
            ConsumoMqttHoraDTO(hora=HORA_2, mensajes=1, bytes_payload=30),
        ],
    )
    return uc


def test_consultar_consumo_mqtt_superadmin_exitoso(mock_use_case):
    app = create_app()
    app.dependency_overrides[get_consumo_mqtt_use_case] = lambda: mock_use_case
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u-admin", "rol": "superadmin"}
    app.dependency_overrides[requiere_rol_superadmin] = lambda: {"sub": "u-admin", "rol": "superadmin"}

    client = TestClient(app)
    response = client.get(
        "/api/v1/telemetria/consumo-mqtt",
        params={
            "device_uid": "ECC9FF005306",
            "desde": "2026-10-29T10:00:00Z",
            "hasta": "2026-10-29T12:00:00Z",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["device_uid"] == "ECC9FF005306"
    assert data["total_mensajes"] == 3
    assert data["total_bytes_payload"] == 180
    assert len(data["horas"]) == 2
    assert "No es el consumo del chip" in data["nota"]
    mock_use_case.ejecutar.assert_called_once()


def test_consultar_consumo_mqtt_requiere_superadmin_rechaza_operador():
    app = create_app()
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u-op", "rol": "operador"}

    client = TestClient(app)
    response = client.get(
        "/api/v1/telemetria/consumo-mqtt",
        params={
            "device_uid": "ECC9FF005306",
            "desde": "2026-10-29T10:00:00Z",
            "hasta": "2026-10-29T12:00:00Z",
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "forbidden"


def test_consultar_consumo_mqtt_desde_mayor_o_igual_a_hasta_devuelve_400():
    app = create_app()
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u-admin", "rol": "superadmin"}
    app.dependency_overrides[requiere_rol_superadmin] = lambda: {"sub": "u-admin", "rol": "superadmin"}

    client = TestClient(app)
    response = client.get(
        "/api/v1/telemetria/consumo-mqtt",
        params={
            "device_uid": "ECC9FF005306",
            "desde": "2026-10-29T12:00:00Z",
            "hasta": "2026-10-29T10:00:00Z",
        },
    )

    assert response.status_code == 400
    assert "desde debe ser anterior a hasta" in response.json()["detail"]
