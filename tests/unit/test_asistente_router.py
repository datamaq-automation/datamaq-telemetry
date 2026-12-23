"""tests/unit/test_asistente_router.py — `/asistente/preguntar` responde un texto fijo, sin leer datos (#321)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import get_db_session

RUTA = "/api/v1/asistente/preguntar"


def _sin_base() -> None:
    raise AssertionError("La ruta no debe abrir la base de datos")


def _cliente(rol: str, organizacion_id: str | None) -> TestClient:
    app = create_app(get_settings())
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u-1", "rol": rol, "org": organizacion_id}
    app.dependency_overrides[get_db_session] = _sin_base
    return TestClient(app)


@pytest.fixture(params=["false", "true"])
def bloqueo_de_costos(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("COSTOS_BLOQUEADOS_A_OPERADOR", request.param)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.usefixtures("bloqueo_de_costos")
@pytest.mark.parametrize(("rol", "org"), [("operador", "org-1"), ("admin", "org-1"), ("superadmin", None)])
def test_responde_el_texto_fijo_a_todos_los_roles(rol: str, org: str | None) -> None:
    # Mismo cuerpo que manda la app publicada, con el consentimiento de IA encendido.
    cuerpo = {"pregunta": "¿Cuántas alertas hay?", "conversacion_id": "c-1", "usuario_consiente_envio_groq": True}
    respuesta = _cliente(rol, org).post(RUTA, json=cuerpo)
    assert respuesta.status_code == 200, respuesta.text
    datos = respuesta.json()
    assert "Soporte Técnico WhatsApp" in datos.pop("respuesta")
    assert datos == {
        "intencion_detectada": None,
        "consentimiento_requerido": False,
        "enviado_a_groq": False,
        "razon_sin_groq": None,
    }


def test_exige_sesion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    get_settings.cache_clear()
    try:
        assert TestClient(create_app(get_settings())).post(RUTA, json={"pregunta": "hola"}).status_code == 401
    finally:
        get_settings.cache_clear()


def test_valida_la_pregunta() -> None:
    assert _cliente("operador", "org-1").post(RUTA, json={"pregunta": "a"}).status_code == 422
