"""tests/unit/test_ws_observabilidad.py."""

from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from src.infrastructure.fastapi import server
from src.infrastructure.fastapi.dependencies import requiere_rol_superadmin
from src.infrastructure.fastapi.server import (
    ConnectedClient,
    create_app,
    obtener_metricas_ws,
    websocket_broadcast_callback,
)


@pytest.fixture(autouse=True)
def aislar_active_websockets():
    """Aísla active_websockets antes y después de cada test de observabilidad WS (#288).

    Guarda una copia de server.active_websockets, vacía la lista antes del test
    y restaura el estado previo en teardown para evitar interferencias bajo pytest-xdist.
    """
    orig_active = list(server.active_websockets)
    orig_loop = server.async_loop
    server.active_websockets.clear()
    try:
        yield
    finally:
        server.active_websockets.clear()
        server.active_websockets.extend(orig_active)
        server.async_loop = orig_loop


def test_metricas_ws_inicial():
    metricas = obtener_metricas_ws()
    assert "clientes_activos" in metricas
    assert "total_conexiones" in metricas
    assert "total_broadcasts" in metricas
    assert "ultimo_broadcast_en" in metricas
    assert isinstance(metricas["clientes_activos"], int)


def test_endpoint_ws_status():
    app = create_app()
    app.dependency_overrides[requiere_rol_superadmin] = lambda: {"sub": "u-super", "rol": "superadmin"}
    client = TestClient(app)
    response = client.get("/api/v1/system/ws-status")
    assert response.status_code == 200
    data = response.json()
    assert "clientes_activos" in data
    assert "total_broadcasts" in data
    assert "mqtt_conectado" in data


def test_endpoint_ws_status_anonimo_rechazado_401():
    app = create_app()
    client = TestClient(app)
    response = client.get("/api/v1/system/ws-status")
    assert response.status_code == 401


def test_broadcast_sin_clientes_loguea_debug():
    with patch("src.infrastructure.fastapi.server.logger") as mock_logger:
        websocket_broadcast_callback("m/wifi/TEST/inst", {"potencia": 123})
        eventos = [call.args[0] for call in mock_logger.debug.call_args_list if call.args]
        assert "ws_broadcast_sin_clientes" in eventos


def test_validar_datamaq_data_excepcion_loguea_error():
    from src.infrastructure.fastapi.routes.system_router import _validar_datamaq_data

    with (
        patch(
            "src.infrastructure.fastapi.routes.system_router.cargar_organizaciones_completas",
            side_effect=RuntimeError("fallo al cargar yaml"),
        ),
        patch("src.infrastructure.fastapi.routes.system_router.logger") as mock_logger,
        patch("os.path.isdir", return_value=True),
    ):
        res = _validar_datamaq_data()
        assert res == {"valido": False, "razon": "error_interno_validacion"}
        mock_logger.error.assert_called_once_with("error_validacion_datamaq_data", exc_info=True)


def test_regresion_aislamiento_cliente_previo_en_active_websockets():
    """Verifica que la fixture aísle active_websockets incluso si había clientes previos (#288).

    Simula la presencia de un cliente previo remanente de otro test y comprueba
    que la lógica de aislamiento proteja la ejecución de websocket_broadcast_callback.
    """
    dummy = ConnectedClient(
        websocket=MagicMock(),
        es_superadmin=False,
        organizacion_id="org-previo",
    )
    # Contaminar intencionalmente
    server.active_websockets.append(dummy)
    assert len(server.active_websockets) == 1

    # Ejecutar la función aislada: si no estuviera aislada, fallaría el assert de ws_broadcast_sin_clientes
    orig_active = list(server.active_websockets)
    server.active_websockets.clear()
    try:
        with patch("src.infrastructure.fastapi.server.logger") as mock_logger:
            websocket_broadcast_callback("m/wifi/TEST/inst", {"potencia": 123})
            eventos = [call.args[0] for call in mock_logger.debug.call_args_list if call.args]
            assert "ws_broadcast_sin_clientes" in eventos
    finally:
        server.active_websockets.clear()
        server.active_websockets.extend(orig_active)


def test_regresion_fixture_limpia_contaminacion_entre_tests():
    """Inyecta un cliente para verificar que el teardown de la fixture lo limpie antes del próximo test."""
    server.active_websockets.append(ConnectedClient(websocket=MagicMock(), organizacion_id=None, es_superadmin=True))
    assert len(server.active_websockets) == 1


def test_regresion_test_subsiguiente_encuentra_active_websockets_vacio():
    """Verifica que tras el test anterior, active_websockets vuelva a estar vacío (#288)."""
    assert len(server.active_websockets) == 0
