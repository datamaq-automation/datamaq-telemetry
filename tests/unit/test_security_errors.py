"""tests/unit/test_security_errors.py — Exception handler global devuelve 500 genérico sin exponer stack."""

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from src.infrastructure.fastapi.middleware import RequestIdMiddleware
from src.infrastructure.fastapi.server import manejar_excepcion_no_mapeada


def _app_con_handler() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    app.add_exception_handler(Exception, manejar_excepcion_no_mapeada)

    @app.get("/boom")
    def boom():
        raise Exception("secreto-del-stack")

    @app.get("/no-encontrado")
    def no_encontrado():
        raise HTTPException(status_code=404, detail="no_encontrado")

    return app


def test_excepcion_no_mapeada_devuelve_500_sin_detalles():
    client = TestClient(_app_con_handler(), raise_server_exceptions=False)
    respuesta = client.get("/boom")

    assert respuesta.status_code == 500
    assert respuesta.json() == {"detail": "error_interno"}
    assert "secreto-del-stack" not in respuesta.text
    assert respuesta.headers.get("X-Request-ID") is not None


def test_http_exception_mapeada_no_se_convierte_en_500():
    client = TestClient(_app_con_handler(), raise_server_exceptions=False)
    respuesta = client.get("/no-encontrado")

    assert respuesta.status_code == 404
    assert respuesta.json() == {"detail": "no_encontrado"}


def test_excepcion_no_mapeada_db_loguea_estructurado_sin_fuga():
    from unittest.mock import patch

    class DBErrorFake(Exception):
        orig = "1054: Unknown column"
        statement = "SELECT foo FROM bar"

    app = FastAPI()
    app.add_exception_handler(Exception, manejar_excepcion_no_mapeada)

    @app.get("/db-boom")
    def db_boom():
        raise DBErrorFake("fail")

    client = TestClient(app, raise_server_exceptions=False)
    with patch("src.infrastructure.fastapi.server.logger") as mock_logger:
        respuesta = client.get("/db-boom")

    assert respuesta.status_code == 500
    assert respuesta.json() == {"detail": "error_interno"}
    assert "Unknown column" not in respuesta.text
    mock_logger.error.assert_called_once()
    assert mock_logger.error.call_args.args == ("excepcion_no_mapeada",)
    kwargs = mock_logger.error.call_args.kwargs
    assert "Unknown column" in kwargs.get("db_error", "")
    assert "SELECT foo FROM bar" in kwargs.get("db_statement", "")
