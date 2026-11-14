"""tests/unit/test_error_handler.py."""

from unittest.mock import MagicMock

import pytest
from starlette.datastructures import URL
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from structlog.testing import capture_logs

from src.infrastructure.fastapi.error_handler import es_sonda_sospechosa, manejar_404


@pytest.mark.parametrize(
    "path",
    [
        "/api/graphql",
        "/graphql",
        "/api/gql",
        "/gql",
        "/v1/graphql/query",
        "/api/actuator/env",
        "/actuator",
        "/actuator/health",
        "/_matrix/client/versions",
        "/api/auth/session",
        "/auth/session",
    ],
)
def test_es_sonda_sospechosa_nuevos_patrones(path: str) -> None:
    assert es_sonda_sospechosa(path) is True


@pytest.mark.parametrize(
    "path",
    [
        "/.env",
        "/wp-admin",
        "/phpmyadmin",
        "/index.php",
        "/docker-compose.yml",
        "/proc/self/environ",
        "/service_account.json",
    ],
)
def test_es_sonda_sospechosa_patrones_previos(path: str) -> None:
    assert es_sonda_sospechosa(path) is True


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/dispositivos",
        "/api/v1/auth/login",
        "/health/ready",
        "/health/live",
        "/",
        "",
    ],
)
def test_es_sonda_sospechosa_rutas_legitimas(path: str) -> None:
    assert es_sonda_sospechosa(path) is False


def _crear_request_falsa(path: str, method: str = "GET") -> Request:
    request = MagicMock(spec=Request)
    request.url = URL(f"http://testserver{path}")
    request.method = method
    request.client = MagicMock()
    request.client.host = "192.168.1.50"
    request.headers = {}
    return request


def test_manejar_404_sonda_sospechosa_emite_warning() -> None:
    request = _crear_request_falsa("/api/graphql", method="POST")
    exc = StarletteHTTPException(status_code=404, detail="Not Found")

    with capture_logs() as logs:
        respuesta = manejar_404(request, exc)

    assert respuesta.status_code == 404
    sondas = [ev for ev in logs if ev.get("event") == "sonda_sospechosa"]
    assert len(sondas) == 1
    assert sondas[0]["path"] == "/api/graphql"
    assert sondas[0]["metodo"] == "POST"
    assert sondas[0]["log_level"] == "warning"


def test_manejar_404_ruta_no_encontrada_normal_emite_info() -> None:
    request = _crear_request_falsa("/api/v1/recurso_inexistente", method="GET")
    exc = StarletteHTTPException(status_code=404, detail="Not Found")

    with capture_logs() as logs:
        respuesta = manejar_404(request, exc)

    assert respuesta.status_code == 404
    rutas_no_encontradas = [ev for ev in logs if ev.get("event") == "ruta_no_encontrada"]
    assert len(rutas_no_encontradas) == 1
    assert rutas_no_encontradas[0]["path"] == "/api/v1/recurso_inexistente"
    assert rutas_no_encontradas[0]["metodo"] == "GET"
    assert rutas_no_encontradas[0]["log_level"] == "info"


def test_manejar_error_http_error_negocio_incluye_path_y_metodo() -> None:
    import structlog
    from fastapi import HTTPException

    from src.domain.telemetria.exceptions import DispositivoNoEncontradoError
    from src.infrastructure.fastapi.error_handler import manejar_error_http

    structlog.contextvars.bind_contextvars(
        request_id="req-test-4xx",
        path="/api/v1/dispositivos/bf2c/invalido",
        metodo="PUT",
    )
    try:
        with capture_logs() as logs:
            with pytest.raises(HTTPException) as exc_info:
                manejar_error_http(DispositivoNoEncontradoError("bf2c"))

        assert exc_info.value.status_code == 404
        negocio = [ev for ev in logs if ev.get("event") == "error_negocio"]
        assert len(negocio) == 1
        assert negocio[0]["codigo"] == 404
        assert negocio[0]["path"] == "/api/v1/dispositivos/bf2c/invalido"
        assert negocio[0]["metodo"] == "PUT"
        assert negocio[0]["request_id"] == "req-test-4xx"
    finally:
        structlog.contextvars.clear_contextvars()
