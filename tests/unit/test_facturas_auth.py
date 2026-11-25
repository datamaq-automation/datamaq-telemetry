# tests/unit/test_facturas_auth.py
"""Autenticación de los endpoints de facturas (#193).

Monta el router con la autenticación REAL (`get_usuario_actual` con JWT firmado), sin sobrescribirla,
para verificar: sin token → 401, token válido → camino feliz, rol `solo_lectura` → bloqueado por el
middleware de escritura, y el límite de 10 MiB sigue aplicando con autenticación activa.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.dependencies import (
    get_oauth_repository,
    get_tokens_mcp_repository,
    get_usuarios_repository,
)
from src.infrastructure.fastapi.routes.facturas_router import (
    MAX_TAMANO_PDF_BYTES,
    get_parsear_factura_pdf_use_case,
    router,
)
from src.infrastructure.fastapi.solo_lectura_middleware import BloqueoEscrituraSoloLecturaMiddleware
from src.infrastructure.settings.config import get_settings

ROL_SOLO_LECTURA = "solo_lectura"
PDF_OK = ("factura.pdf", b"contenido PDF", "application/pdf")
INFORME_OK = {
    "distribuidora": "EDELAP",
    "cosPhi": 0.90,
    "potenciaMaximaRegistradaKw": 500,
    "totalAPagarArs": 100000,
}


def _settings_con_auth() -> SimpleNamespace:
    """Settings reales con AUTH_REQUIRED forzado: el valor de los tests no depende del .env."""
    real = get_settings()
    return SimpleNamespace(
        AUTH_REQUIRED=True,
        API_SECRET_KEY=real.API_SECRET_KEY,
        API_SECRET_KEY_ANTERIOR=None,
        AUTH_COOKIE_NOMBRE=real.AUTH_COOKIE_NOMBRE,
    )


def _token(rol: str) -> str:
    return JwtTokenService(get_settings().API_SECRET_KEY).generar(
        usuario_id="usuario-facturas-test",
        usuario="facturas_test@datamaq.com",
        expira_en=datetime.now(timezone.utc) + timedelta(hours=1),
        rol=rol,
        organizacion_id="org_durax_1",
    )


def _headers(rol: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(rol)}"}


@pytest.fixture
def app_con_auth(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    # El `get_settings` de dependencies es el que decide AUTH_REQUIRED en get_usuario_actual.
    monkeypatch.setattr("src.infrastructure.fastapi.dependencies.get_settings", lambda: _settings_con_auth())
    app = FastAPI()
    app.include_router(router)
    # Sin repositorios: la validez de la sesión se resuelve solo con el token (sin base de datos).
    app.dependency_overrides[get_usuarios_repository] = lambda: None
    app.dependency_overrides[get_oauth_repository] = lambda: None
    app.dependency_overrides[get_tokens_mcp_repository] = lambda: None
    return app


@pytest.fixture
def client(app_con_auth: FastAPI) -> TestClient:
    return TestClient(app_con_auth)


def _usar_caso_de_uso_simulado(app: FastAPI) -> MagicMock:
    mock = MagicMock()
    mock.ejecutar.return_value = FacturaParseadaDTO(
        distribuidora="EDELAP", periodo="2024-11", total_a_pagar_ars=21031736.78
    )
    app.dependency_overrides[get_parsear_factura_pdf_use_case] = lambda: mock
    return mock


# --- Sin token: 401 en ambos endpoints -------------------------------------------------------------


def test_parsear_pdf_sin_token_responde_401(client: TestClient) -> None:
    response = client.post("/api/v1/facturas/parsear-pdf", files={"file": PDF_OK})
    assert response.status_code == 401


def test_generar_informe_sin_token_responde_401(client: TestClient) -> None:
    response = client.post("/api/v1/facturas/generar-informe", json=INFORME_OK)
    assert response.status_code == 401


def test_token_invalido_responde_401(client: TestClient) -> None:
    response = client.post(
        "/api/v1/facturas/generar-informe",
        json=INFORME_OK,
        headers={"Authorization": "Bearer no-es-un-jwt"},
    )
    assert response.status_code == 401


# --- Token válido: camino feliz --------------------------------------------------------------------


def test_parsear_pdf_con_token_valido_responde_200(app_con_auth: FastAPI, client: TestClient) -> None:
    mock = _usar_caso_de_uso_simulado(app_con_auth)

    response = client.post("/api/v1/facturas/parsear-pdf", files={"file": PDF_OK}, headers=_headers("operador"))

    assert response.status_code == 200
    assert response.json()["distribuidora"] == "EDELAP"
    mock.ejecutar.assert_called_once_with(b"contenido PDF")


def test_generar_informe_con_token_valido_responde_200(client: TestClient) -> None:
    response = client.post("/api/v1/facturas/generar-informe", json=INFORME_OK, headers=_headers("operador"))

    assert response.status_code == 200
    assert response.json()["cosPhiObjetivo"] == 0.98


# --- Rol solo_lectura: lo bloquea el middleware de escritura ---------------------------------------


def test_solo_lectura_no_puede_usar_los_endpoints_de_facturas(app_con_auth: FastAPI) -> None:
    # Documenta la política vigente (no se cambió): el middleware `BloqueoEscrituraSoloLecturaMiddleware`
    # responde 403 a cualquier método que no sea de lectura cuando el token es `solo_lectura`. Los dos
    # endpoints son POST, así que el rol de solo lectura no los usa. Se monta el middleware real, igual
    # que en `registrar_guard_solo_lectura`.
    settings = get_settings()
    app_con_auth.add_middleware(
        BloqueoEscrituraSoloLecturaMiddleware,
        secreto=settings.API_SECRET_KEY,
        secreto_anterior="",
        nombre_cookie=settings.AUTH_COOKIE_NOMBRE,
    )
    cliente = TestClient(app_con_auth)

    response = cliente.post("/api/v1/facturas/generar-informe", json=INFORME_OK, headers=_headers(ROL_SOLO_LECTURA))

    assert response.status_code == 403
    assert "solo_lectura" in response.json()["detail"]


# --- Límite de payload con autenticación activa ----------------------------------------------------


def test_limite_de_10_mib_sigue_aplicando_con_token_valido(app_con_auth: FastAPI, client: TestClient) -> None:
    mock = _usar_caso_de_uso_simulado(app_con_auth)
    contenido = b"x" * (MAX_TAMANO_PDF_BYTES + 1)

    response = client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("grande.pdf", contenido, "application/pdf")},
        headers=_headers("operador"),
    )

    assert response.status_code == 413
    mock.ejecutar.assert_not_called()


def test_limite_de_10_mib_no_se_evalua_sin_token(client: TestClient) -> None:
    # Sin token la petición se rechaza con 401 antes de leer el archivo: el límite no es la defensa aquí.
    contenido = b"x" * (MAX_TAMANO_PDF_BYTES + 1)
    response = client.post("/api/v1/facturas/parsear-pdf", files={"file": ("grande.pdf", contenido, "application/pdf")})
    assert response.status_code == 401
