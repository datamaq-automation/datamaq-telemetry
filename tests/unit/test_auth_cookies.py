"""tests/unit/test_auth_cookies.py — Verifica política dinámica de cookies SameSite y Secure."""

from starlette.requests import Request

from src.infrastructure.fastapi.auth_cookies import resolver_politica_cookie
from src.infrastructure.settings.config import Settings


def _crear_dummy_request(headers_dict: dict[str, str]) -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers_dict.items()],
    }
    req = Request(scope)
    return req


CLAVE_SECRETA = "clave-secreta-fuerte-para-test-1234567890"
DB_PASSWORD_PROD = "password-seguro-db-123"


def test_resolver_politica_cookie_sin_request():
    settings = Settings(
        _env_file=None,
        DEBUG=False,
        API_SECRET_KEY=CLAVE_SECRETA,
        DB_PASSWORD=DB_PASSWORD_PROD,
        DEFAULT_USER_PASSWORD="clave-test-valida",
    )
    samesite, secure = resolver_politica_cookie(None, settings)
    assert samesite == settings.AUTH_COOKIE_SAMESITE
    assert secure is True


def test_resolver_politica_cookie_origen_nativo():
    settings = Settings(
        _env_file=None,
        DEBUG=False,
        API_SECRET_KEY=CLAVE_SECRETA,
        DB_PASSWORD=DB_PASSWORD_PROD,
        DEFAULT_USER_PASSWORD="clave-test-valida",
        CORS_ORIGINS="https://app.datamaq.com.ar",
        AUTH_COOKIE_SAMESITE="strict",
    )
    req = _crear_dummy_request({"origin": "https://app.datamaq.com.ar"})
    samesite, secure = resolver_politica_cookie(req, settings)
    assert samesite == "strict"
    assert secure is True


def test_resolver_politica_cookie_origen_no_autorizado():
    settings = Settings(
        _env_file=None,
        DEBUG=False,
        API_SECRET_KEY=CLAVE_SECRETA,
        DB_PASSWORD=DB_PASSWORD_PROD,
        DEFAULT_USER_PASSWORD="clave-test-valida",
        CORS_ORIGINS="https://app.datamaq.com.ar",
        AUTH_COOKIE_SAMESITE="strict",
    )
    req = _crear_dummy_request({"origin": "https://malicious-site.com"})
    samesite, secure = resolver_politica_cookie(req, settings)
    assert samesite == "strict"
    assert secure is True


def test_resolver_politica_cookie_atacante_con_referer_falsificado():
    settings = Settings(
        _env_file=None,
        DEBUG=False,
        API_SECRET_KEY=CLAVE_SECRETA,
        DB_PASSWORD=DB_PASSWORD_PROD,
        DEFAULT_USER_PASSWORD="clave-test-valida",
        CORS_ORIGINS="https://app.datamaq.com.ar",
        AUTH_COOKIE_SAMESITE="strict",
    )
    # Origin atacante pero Referer intentando spoofing de Cybersyn
    req = _crear_dummy_request(
        {
            "origin": "https://malicious-site.com",
            "referer": "https://app.cybersyn.com.ar/login",
        }
    )
    samesite, secure = resolver_politica_cookie(req, settings)
    assert samesite == "strict"
    assert secure is True


def test_resolver_politica_cookie_origen_cybersyn_autorizado():
    settings = Settings(
        _env_file=None,
        DEBUG=False,
        API_SECRET_KEY=CLAVE_SECRETA,
        DB_PASSWORD=DB_PASSWORD_PROD,
        DEFAULT_USER_PASSWORD="clave-test-valida",
        CORS_ORIGINS="https://app.datamaq.com.ar",
    )
    req = _crear_dummy_request({"origin": "https://app.cybersyn.com.ar"})
    samesite, secure = resolver_politica_cookie(req, settings)
    assert samesite == "none"
    assert secure is True
