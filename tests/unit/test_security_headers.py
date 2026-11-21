"""tests/unit/test_security_headers.py — Middleware de headers de seguridad en toda respuesta."""

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from src.infrastructure.fastapi.security_headers import SecurityHeadersMiddleware
from src.infrastructure.settings.config import Settings


def _app_con_headers(settings: Settings) -> FastAPI:
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware, settings=settings)

    @app.get("/ping")
    def ping():
        return {"ok": True}

    @app.get("/error-400")
    def error_400():
        raise HTTPException(status_code=400, detail="bad_request")

    @app.get("/error-404")
    def error_404():
        raise HTTPException(status_code=404, detail="not_found")

    @app.get("/error-500")
    def error_500():
        raise HTTPException(status_code=500, detail="internal_error")

    return app


def _settings_prod() -> Settings:
    return Settings(
        _env_file=None,
        DEBUG=False,
        API_SECRET_KEY="secreto-fuerte-123456",
        OTP_HMAC_KEY="clave-otp-de-prueba-0123456789",
        DB_PASSWORD="clave-segura",
    )


def _settings_dev() -> Settings:
    return Settings(_env_file=None, DEBUG=True)


def test_headers_basicos_presentes():
    client = TestClient(_app_con_headers(_settings_prod()))
    respuesta = client.get("/ping")

    assert respuesta.headers["X-Content-Type-Options"] == "nosniff"
    assert respuesta.headers["X-Frame-Options"] == "DENY"
    assert respuesta.headers["Referrer-Policy"] == "no-referrer"


def test_hsts_presente_en_produccion():
    client = TestClient(_app_con_headers(_settings_prod()))
    respuesta = client.get("/ping")

    assert respuesta.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"


def test_hsts_ausente_en_debug():
    client = TestClient(_app_con_headers(_settings_dev()))
    respuesta = client.get("/ping")

    assert "Strict-Transport-Security" not in respuesta.headers


def test_headers_owasp_adicionales_presentes():
    client = TestClient(_app_con_headers(_settings_prod()))
    respuesta = client.get("/ping")

    assert "Permissions-Policy" in respuesta.headers
    assert respuesta.headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert respuesta.headers["Cross-Origin-Resource-Policy"] == "same-origin"


def test_csp_por_defecto_en_api():
    client = TestClient(_app_con_headers(_settings_prod()))
    respuesta = client.get("/ping")

    assert respuesta.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none';"


def test_csp_presente_si_configurado():
    settings = Settings(_env_file=None, DEBUG=True, CSP_HEADER="default-src 'self'")
    client = TestClient(_app_con_headers(settings))
    respuesta = client.get("/ping")

    assert respuesta.headers["Content-Security-Policy"] == "default-src 'self'"


def test_headers_presentes_en_respuestas_4xx():
    client = TestClient(_app_con_headers(_settings_prod()))
    for ruta, codigo in [("/error-400", 400), ("/error-404", 404), ("/ruta-inexistente", 404)]:
        resp = client.get(ruta)
        assert resp.status_code == codigo
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
        assert resp.headers["X-Frame-Options"] == "DENY"
        assert "Permissions-Policy" in resp.headers
        assert "Content-Security-Policy" in resp.headers


def test_headers_presentes_en_respuestas_5xx():
    client = TestClient(_app_con_headers(_settings_prod()), raise_server_exceptions=False)
    resp = client.get("/error-500")
    assert resp.status_code == 500
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "Permissions-Policy" in resp.headers
    assert "Content-Security-Policy" in resp.headers
