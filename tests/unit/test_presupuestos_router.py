# tests/unit/test_presupuestos_router.py
"""Tests unitarios para presupuestos_router en FastAPI (D23)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.infrastructure.fastapi.routes.presupuestos_router import (
    get_repositorio_pricing,
    router,
)
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.yaml.repositorio_pricing_yaml import RepositorioPricingYaml

_TOKEN_PRUEBA = "token-servicio-interno-test-d23"


@pytest.fixture
def client(tmp_path):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        DEBUG=True,
        DEFAULT_USER_PASSWORD="test-password-123",
        DATAMAQ_INTERNAL_SERVICE_TOKEN=_TOKEN_PRUEBA,
    )
    app.dependency_overrides[get_repositorio_pricing] = lambda: RepositorioPricingYaml(
        config_path=tmp_path / "inexistente.yaml"
    )
    return TestClient(app)


def test_calcular_presupuesto_obra_sin_token(client):
    """Rechaza petición si no se provee cabecera X-Service-Token."""
    response = client.post("/api/v1/presupuestos/obra", json={"cp": "1619"})
    assert response.status_code == 401
    assert "Token de servicio" in response.json()["detail"]


def test_calcular_presupuesto_obra_token_invalido(client):
    """Rechaza petición si el token de servicio no coincide."""
    response = client.post(
        "/api/v1/presupuestos/obra",
        json={"cp": "1619"},
        headers={"X-Service-Token": "token-falso-inseguro"},
    )
    assert response.status_code == 401


def test_calcular_presupuesto_obra_fail_closed_si_token_no_configurado(tmp_path):
    """Si DATAMAQ_INTERNAL_SERVICE_TOKEN está vacío, rechaza cualquier petición (fail-closed)."""
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        DEBUG=True,
        DEFAULT_USER_PASSWORD="test-password-123",
        DATAMAQ_INTERNAL_SERVICE_TOKEN="",
    )
    app.dependency_overrides[get_repositorio_pricing] = lambda: RepositorioPricingYaml(
        config_path=tmp_path / "inexistente.yaml"
    )
    c = TestClient(app)
    response = c.post("/api/v1/presupuestos/obra", json={"cp": "1619"}, headers={"X-Service-Token": ""})
    assert response.status_code == 401


def test_calcular_presupuesto_obra_exitoso(client):
    """Calcula y devuelve presupuesto cuando se provee el service token adecuado."""
    payload = {
        "cp": "1619",
        "aplico_diagnostico_previo": True,
        "codigos_subitems": ["b", "e"],
        "telefono_cliente": "1199887766",
    }
    response = client.post(
        "/api/v1/presupuestos/obra",
        json=payload,
        headers={"X-Service-Token": _TOKEN_PRUEBA},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total_neto_ars"] > 0
    assert data["diagnostico_previo_bonificado_ars"] == 55000.0
    assert len(data["subitems"]) == 2
    assert "1199887766" in data["enlace_whatsapp"]
