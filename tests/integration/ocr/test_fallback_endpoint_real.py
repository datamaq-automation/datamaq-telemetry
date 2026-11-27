"""tests/integration/ocr/test_fallback_endpoint_real.py — el endpoint de facturas con el Tesseract REAL (#197).

Un PDF sintético que contiene solo una imagen (como un escaneo) entra por `POST /api/v1/facturas/parsear-pdf` con el
router, el extractor y el OCR reales; solo se simulan la autenticación y la `Settings`. Como con
`test_texto_pdf_escaneado_real.py`, no se prueba el parseo de una factura real: el texto del OCR sintético no es una
factura de EDELAP. Se comprueba el recorrido y las respuestas:

- fallback encendido: el OCR se ejecuta y su texto llega al parser, que lo rechaza por la distribuidora (422); no es
  el "PDF sin texto extraíble" del fallback apagado ni un error 5xx;
- fallback apagado: el PDF escaneado responde 422 como antes y no se lanza Tesseract.

Si `tesseract` no está en el PATH, el módulo se OMITE. La prueba con facturas reales de EDELAP es manual y está
descrita en `docs/validacion-ocr-facturas-reales.md`.
"""

import shutil
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.routes.facturas_router import router
from src.infrastructure.ocr import texto_pdf_escaneado
from src.infrastructure.settings.config import get_settings
from tests.integration.ocr.test_texto_pdf_escaneado_real import _pdf_escaneado

pytestmark = pytest.mark.skipif(
    shutil.which("tesseract") is None,
    reason="Tesseract no está instalado (no figura en el PATH): no se puede probar el endpoint con el motor real.",
)

RUTA = "/api/v1/facturas/parsear-pdf"


def _post(habilitado: bool):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "test", "rol": "operador"}
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(
        OCR_FALLBACK_HABILITADO=habilitado, OCR_MAX_CONCURRENTES=2
    )
    return TestClient(app).post(RUTA, files={"file": ("factura.pdf", _pdf_escaneado(), "application/pdf")})


@pytest.fixture(autouse=True)
def _semaforos_limpios():
    texto_pdf_escaneado.reiniciar_semaforos_de_ocr()
    yield
    texto_pdf_escaneado.reiniciar_semaforos_de_ocr()


def test_con_el_fallback_encendido_el_ocr_real_alimenta_al_parser():
    response = _post(habilitado=True)

    assert response.status_code == 422
    assert "Distribuidora no soportada" in response.json()["detail"]  # el texto del OCR llegó al parser


def test_con_el_fallback_apagado_el_pdf_escaneado_responde_422_sin_ocr(monkeypatch):
    def no_debe_llamarse(*args, **kwargs):
        raise AssertionError("Tesseract no debe ejecutarse con el fallback apagado")

    monkeypatch.setattr(texto_pdf_escaneado, "extraer_texto_pdf_escaneado", no_debe_llamarse)

    response = _post(habilitado=False)

    assert response.status_code == 422
    assert response.json()["detail"] == "El PDF no contiene texto extraíble."
