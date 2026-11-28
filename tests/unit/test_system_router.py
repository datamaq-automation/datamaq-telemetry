"""tests/unit/test_system_router.py — Tests para system_router y endpoints de health check (Issue #144)."""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from src.infrastructure.fastapi.server import create_app


def _cliente_con_sistema_saludable(auth: bool = True):
    app = create_app()
    if auth:
        from src.infrastructure.settings.config import Settings, get_settings

        app.dependency_overrides[get_settings] = lambda: Settings(OBSERVABILITY_TOKEN="sys-obs-test")
        return TestClient(app, headers={"X-Observability-Token": "sys-obs-test"})
    return TestClient(app)


@patch("src.infrastructure.fastapi.routes.system_router._validar_datamaq_data", return_value={"valido": True})
@patch(
    "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones", return_value={"sincronizado": True}
)
@patch("src.infrastructure.fastapi.routes.system_router.verificar_conexion_db", return_value=True)
@patch("src.infrastructure.fastapi.routes.system_router.get_mqtt_listener")
def test_head_health_retorna_200_body_vacio(mock_listener, mock_db, mock_migr, mock_data):
    """HEAD /health responde HTTP 200 con cuerpo vacío y cabeceras equivalentes a GET (#144)."""
    mock_l = MagicMock()
    mock_l.esta_conectado.return_value = True
    mock_listener.return_value = mock_l

    client = _cliente_con_sistema_saludable()
    response = client.head("/health")

    assert response.status_code == 200
    assert response.content == b""
    assert response.text == ""
    assert "application/json" in response.headers.get("content-type", "")


@patch("src.infrastructure.fastapi.routes.system_router._validar_datamaq_data", return_value={"valido": True})
@patch(
    "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones", return_value={"sincronizado": True}
)
@patch("src.infrastructure.fastapi.routes.system_router.verificar_conexion_db", return_value=True)
@patch("src.infrastructure.fastapi.routes.system_router.get_mqtt_listener")
def test_head_health_ready_retorna_200_body_vacio(mock_listener, mock_db, mock_migr, mock_data):
    """HEAD /health/ready responde HTTP 200 con cuerpo vacío y cabeceras equivalentes a GET (#144)."""
    mock_l = MagicMock()
    mock_l.esta_conectado.return_value = True
    mock_listener.return_value = mock_l

    client = _cliente_con_sistema_saludable()
    response = client.head("/health/ready")

    assert response.status_code == 200
    assert response.content == b""
    assert response.text == ""
    assert "application/json" in response.headers.get("content-type", "")


def test_head_health_live_retorna_200_body_vacio():
    """HEAD /health/live responde HTTP 200 con cuerpo vacío y cabeceras equivalentes a GET (#144)."""
    client = _cliente_con_sistema_saludable()
    response = client.head("/health/live")

    assert response.status_code == 200
    assert response.content == b""
    assert response.text == ""
    assert "application/json" in response.headers.get("content-type", "")


def test_get_health_live_retorna_200_con_json():
    """GET /health/live sigue retornando JSON válido con status alive."""
    client = _cliente_con_sistema_saludable()
    response = client.get("/health/live")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "alive"
    assert "timestamp" in data


@patch("src.infrastructure.fastapi.routes.system_router._verificar_estado_mcp", return_value=True)
@patch("src.infrastructure.fastapi.routes.system_router._validar_datamaq_data", return_value={"valido": True})
@patch(
    "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones", return_value={"sincronizado": True}
)
@patch("src.infrastructure.fastapi.routes.system_router.verificar_conexion_db", return_value=True)
@patch("src.infrastructure.fastapi.routes.system_router.get_mqtt_listener")
def test_get_health_ready_incluye_mcp_activo_true(mock_listener, mock_db, mock_migr, mock_data, mock_mcp):
    """GET /health/ready expone mcp_activo: True en su JSON de respuesta."""
    mock_l = MagicMock()
    mock_l.esta_conectado.return_value = True
    mock_listener.return_value = mock_l

    client = _cliente_con_sistema_saludable()
    response = client.get("/health/ready")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["mcp_activo"] is True
    assert data["database_conectada"] is True


@patch(
    "src.infrastructure.fastapi.routes.system_router._leer_build_info",
    return_value={"commit": "abc1234", "rama": "main"},
)
@patch("src.infrastructure.fastapi.routes.system_router._verificar_estado_mcp", return_value=True)
@patch("src.infrastructure.fastapi.routes.system_router._validar_datamaq_data", return_value={"valido": True})
@patch(
    "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones", return_value={"sincronizado": True}
)
@patch("src.infrastructure.fastapi.routes.system_router.verificar_conexion_db", return_value=True)
@patch("src.infrastructure.fastapi.routes.system_router.get_mqtt_listener")
def test_get_health_ready_expone_commit_desplegado(mock_listener, mock_db, mock_migr, mock_data, mock_mcp, mock_build):
    """GET /health/ready expone el campo `commit` del build desplegado (#26) para detectar divergencia main vs producción."""
    mock_listener.return_value = MagicMock(esta_conectado=MagicMock(return_value=True))

    response = _cliente_con_sistema_saludable().get("/health/ready")

    assert response.status_code == 200
    assert response.json()["commit"] == "abc1234"


@patch("src.infrastructure.fastapi.routes.system_router._verificar_estado_mcp", return_value=False)
@patch("src.infrastructure.fastapi.routes.system_router._validar_datamaq_data", return_value={"valido": True})
@patch(
    "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones", return_value={"sincronizado": True}
)
@patch("src.infrastructure.fastapi.routes.system_router.verificar_conexion_db", return_value=True)
@patch("src.infrastructure.fastapi.routes.system_router.get_mqtt_listener")
def test_get_health_ready_mcp_inactivo_no_degrada_readiness(mock_listener, mock_db, mock_migr, mock_data, mock_mcp):
    """GET /health/ready con mcp_activo: False no degrada el código a 503."""
    mock_l = MagicMock()
    mock_l.esta_conectado.return_value = True
    mock_listener.return_value = mock_l

    client = _cliente_con_sistema_saludable()
    response = client.get("/health/ready")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["mcp_activo"] is False


@patch("src.infrastructure.fastapi.routes.system_router._verificar_estado_mcp", return_value=True)
@patch("src.infrastructure.fastapi.routes.system_router._validar_datamaq_data", return_value={"valido": True})
@patch(
    "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones", return_value={"sincronizado": True}
)
@patch("src.infrastructure.fastapi.routes.system_router.verificar_conexion_db", return_value=False)
@patch("src.infrastructure.fastapi.routes.system_router.get_mqtt_listener")
def test_get_health_ready_db_desconectada_reporta_503_con_mcp_activo(
    mock_listener, mock_db, mock_migr, mock_data, mock_mcp
):
    """GET /health/ready con DB caída retorna 503 pero preserva diagnóstico mcp_activo."""
    mock_l = MagicMock()
    mock_l.esta_conectado.return_value = True
    mock_listener.return_value = mock_l

    client = _cliente_con_sistema_saludable()
    response = client.get("/health/ready")

    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "not_ready"
    assert data["mcp_activo"] is True
    assert data["database_conectada"] is False
    assert "lag_telemetria" in data


@patch("src.infrastructure.fastapi.routes.system_router._verificar_estado_mcp", return_value=True)
@patch("src.infrastructure.fastapi.routes.system_router._validar_datamaq_data", return_value={"valido": True})
@patch(
    "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones", return_value={"sincronizado": True}
)
@patch("src.infrastructure.fastapi.routes.system_router.verificar_conexion_db", return_value=True)
@patch("src.infrastructure.fastapi.routes.system_router.get_mqtt_listener")
def test_get_health_ready_expone_lag_telemetria(mock_listener, mock_db, mock_migr, mock_data, mock_mcp):
    """GET /health/ready expone la métrica de salud del lag de telemetría (#201)."""
    mock_l = MagicMock()
    mock_l.esta_conectado.return_value = True
    mock_listener.return_value = mock_l

    response = _cliente_con_sistema_saludable().get("/health/ready")
    assert response.status_code == 200
    data = response.json()
    assert "lag_telemetria" in data
    assert "dispositivos_con_lag" in data["lag_telemetria"]
    assert "umbral_advertencia_segundos" in data["lag_telemetria"]
