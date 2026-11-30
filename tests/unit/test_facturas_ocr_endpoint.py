"""tests/unit/test_facturas_ocr_endpoint.py — el fallback OCR de `POST /api/v1/facturas/parsear-pdf` de punta a punta.

Se monta el router real con el caso de uso, el extractor y el limitador reales; solo se simula lo externo: la
`Settings` (flag y tope), el texto nativo del PDF cuando hace falta y el OCR (o, para los errores de instalación, el
`subprocess` con el que se consulta a Tesseract). Así se comprueba el cableado completo y las respuestas HTTP:

- con el fallback apagado, el endpoint responde como antes de incorporarlo;
- con el fallback encendido, un PDF escaneado pasa por el OCR y su texto llega al parser;
- Tesseract ausente o sin el idioma `spa` responde 503; un tiempo agotado, 504; un texto ilegible, 422;
- pasado el tope de OCR simultáneos, 503 al instante, y el cupo se libera siempre.

Con el motor real (Tesseract instalado) hay un test de integración en `tests/integration/ocr/`.
"""

import io
import subprocess
import threading
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from src.domain.telemetria.exceptions import (
    FacturaDistribuidoraIlegibleError,
    OcrTiempoExcedidoError,
)
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.routes.facturas_router import router
from src.infrastructure.ocr import procesador_factura_ocr, texto_pdf_escaneado, verificador_tesseract
from src.infrastructure.ocr.clasificador_paginas import TipoPagina
from src.infrastructure.ocr.extractor_texto_ocr import ResultadoOcr
from src.infrastructure.pdfplumber import extractor_factura_en_memoria as extractor
from src.infrastructure.settings.config import get_settings
from tests.unit.test_extractor_factura_en_memoria import ENERGIA_SIMULADA, TEXTO_FACTURA_EDELAP

RUTA = "/api/v1/facturas/parsear-pdf"
ESPERA_MAXIMA_S = 5
PDF_CORRUPTO = b"esto no es un PDF"


def _pdf_escaneado() -> bytes:
    """PDF de una página con solo una imagen (sin capa de texto), como un escaneo."""
    pdf = io.BytesIO()
    Image.new("RGB", (300, 300), "white").save(pdf, format="PDF")
    return pdf.getvalue()


def _cliente(*, habilitado: bool, max_concurrentes: int = 2) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "test", "rol": "operador"}
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(
        OCR_FALLBACK_HABILITADO=habilitado, OCR_MAX_CONCURRENTES=max_concurrentes
    )
    return TestClient(app)


def _post(cliente: TestClient, contenido: bytes):
    return cliente.post(RUTA, files={"file": ("factura.pdf", contenido, "application/pdf")})


class OcrSimulado:
    """Sustituye al OCR de PDF escaneado: registra las llamadas y devuelve un texto o lanza un error."""

    def __init__(self, texto: str = "", error: Exception | None = None, confianza_media: float | None = None) -> None:
        self.texto = texto
        self.error = error
        self.confianza_media = confianza_media
        self.llamadas: list[bytes] = []

    def __call__(self, contenido_pdf: bytes) -> str | ResultadoOcr:
        self.llamadas.append(contenido_pdf)
        if self.error is not None:
            raise self.error
        if self.confianza_media is not None:
            return ResultadoOcr(self.texto, self.confianza_media)
        return self.texto


@pytest.fixture(autouse=True)
def _aislar(monkeypatch):
    texto_pdf_escaneado.reiniciar_semaforos_de_ocr()
    yield
    texto_pdf_escaneado.reiniciar_semaforos_de_ocr()


@pytest.fixture
def edelap(monkeypatch):
    """El parser reconoce la distribuidora y la energía: lo que se prueba es el recorrido, no los regexes."""
    monkeypatch.setattr(extractor, "_normalizar_distribuidora", lambda texto: "EDELAP")
    monkeypatch.setattr(extractor, "_energia_registrada", lambda texto, referencia: ENERGIA_SIMULADA)


def _instalar_ocr(monkeypatch, ocr: OcrSimulado) -> OcrSimulado:
    def reconocer(contenido_pdf: bytes) -> ResultadoOcr | None:
        resultado = ocr(contenido_pdf)
        if isinstance(resultado, ResultadoOcr):
            return resultado
        return ResultadoOcr(resultado, 100.0)

    monkeypatch.setattr(procesador_factura_ocr, "reconocer_pdf_clasificado", reconocer)
    return ocr


# --- Fallback apagado: el endpoint responde como antes ---------------------------------------------------------------


def test_con_el_fallback_apagado_un_pdf_escaneado_responde_422_y_no_usa_el_ocr(monkeypatch):
    ocr = _instalar_ocr(monkeypatch, OcrSimulado(texto=TEXTO_FACTURA_EDELAP))

    response = _post(_cliente(habilitado=False), _pdf_escaneado())

    assert response.status_code == 422
    assert response.json()["detail"] == "El PDF no contiene texto extraíble."  # el mensaje de siempre
    assert ocr.llamadas == []


def test_con_el_fallback_apagado_un_pdf_con_texto_nativo_suficiente_se_parsea(monkeypatch, edelap):
    monkeypatch.setattr(extractor, "_extraer_texto_desde_bytes", lambda contenido: TEXTO_FACTURA_EDELAP)
    ocr = _instalar_ocr(monkeypatch, OcrSimulado())

    response = _post(_cliente(habilitado=False), b"PDF nativo")

    assert response.status_code == 200
    assert response.json()["distribuidora"] == "EDELAP"
    assert ocr.llamadas == []


# --- Fallback encendido ----------------------------------------------------------------------------------------------


def test_con_texto_nativo_suficiente_no_se_invoca_el_ocr(monkeypatch, edelap):
    monkeypatch.setattr(extractor, "_extraer_texto_desde_bytes", lambda contenido: TEXTO_FACTURA_EDELAP)
    ocr = _instalar_ocr(monkeypatch, OcrSimulado(texto="NO DEBE USARSE"))
    monkeypatch.setattr(procesador_factura_ocr, "reconocer_pdf_clasificado", lambda contenido: None)

    response = _post(_cliente(habilitado=True), b"PDF nativo")

    assert response.status_code == 200
    assert response.json()["periodo"] == "2024-11"
    assert response.json()["confianzaMediaOcr"] is None
    assert ocr.llamadas == []


def test_un_pdf_escaneado_pasa_por_el_ocr_y_su_texto_llega_al_parser(monkeypatch, edelap):
    pdf = _pdf_escaneado()
    ocr = _instalar_ocr(monkeypatch, OcrSimulado(texto=TEXTO_FACTURA_EDELAP))

    response = _post(_cliente(habilitado=True), pdf)

    assert response.status_code == 200
    assert response.json()["distribuidora"] == "EDELAP"
    assert response.json()["periodo"] == "2024-11"
    assert response.json()["totalAPagarArs"] == 21031736.78
    assert response.json()["confianzaMediaOcr"] == 100.0
    assert ocr.llamadas == [pdf]


def test_un_pdf_escaneado_devuelve_la_confianza_ocr_en_la_respuesta_http(monkeypatch, edelap):
    pdf = _pdf_escaneado()
    ocr = _instalar_ocr(monkeypatch, OcrSimulado(texto=TEXTO_FACTURA_EDELAP, confianza_media=87.5))

    response = _post(_cliente(habilitado=True), pdf)

    assert response.status_code == 200
    assert response.json()["confianzaMediaOcr"] == 87.5
    assert ocr.llamadas == [pdf]


def test_un_texto_ocr_sin_campos_de_factura_responde_422(monkeypatch):
    monkeypatch.setattr(extractor, "_normalizar_distribuidora", lambda texto: "EDELAP")
    _instalar_ocr(monkeypatch, OcrSimulado(texto="FACTURA EDELAP " * 10))

    response = _post(_cliente(habilitado=True), _pdf_escaneado())

    assert response.status_code == 422
    assert "período" in response.json()["detail"]


def test_un_ocr_ilegible_o_insuficiente_responde_422(monkeypatch):
    error = FacturaDistribuidoraIlegibleError("El OCR devolvió solo 12 caracteres (mínimo 100).")
    _instalar_ocr(monkeypatch, OcrSimulado(error=error))

    response = _post(_cliente(habilitado=True), _pdf_escaneado())

    assert response.status_code == 422
    assert response.json()["detail"] == "El OCR devolvió solo 12 caracteres (mínimo 100)."


def test_un_pdf_corrupto_responde_422_sin_invocar_el_ocr(monkeypatch):
    ocr = _instalar_ocr(monkeypatch, OcrSimulado(texto=TEXTO_FACTURA_EDELAP))

    response = _post(_cliente(habilitado=True), PDF_CORRUPTO)

    assert response.status_code == 422
    assert ocr.llamadas == []


def test_un_tiempo_agotado_del_ocr_responde_504(monkeypatch):
    _instalar_ocr(monkeypatch, OcrSimulado(error=OcrTiempoExcedidoError("detalle interno: página 3, 30 s")))

    response = _post(_cliente(habilitado=True), _pdf_escaneado())

    assert response.status_code == 504
    assert response.json()["detail"] == "ocr_tiempo_excedido"
    assert "detalle interno" not in response.text


# --- Tesseract ausente o sin el idioma español (verificador real, `subprocess` simulado) -----------------------------


def _simular_tesseract(monkeypatch, *, salida: bytes | None = None, error: Exception | None = None) -> None:
    monkeypatch.setattr(
        procesador_factura_ocr,
        "clasificar_paginas_pdf",
        lambda contenido: [SimpleNamespace(numero=1, tipo=TipoPagina.ESCANEADA)],
    )

    def ejecutar(*args, **kwargs):
        if error is not None:
            raise error
        return SimpleNamespace(returncode=0, stdout=salida or b"", stderr=b"")

    monkeypatch.setattr(verificador_tesseract.subprocess, "run", ejecutar)


def test_con_tesseract_ausente_responde_503(monkeypatch):
    _simular_tesseract(monkeypatch, error=FileNotFoundError("tesseract"))

    response = _post(_cliente(habilitado=True), _pdf_escaneado())

    assert response.status_code == 503
    assert response.json()["detail"] == "ocr_no_disponible"
    assert "tesseract" not in response.text.lower().replace("ocr_no_disponible", "")


def test_con_tesseract_sin_el_idioma_espanol_responde_503(monkeypatch):
    _simular_tesseract(monkeypatch, salida=b"List of available languages (2):\neng\nosd\n")

    response = _post(_cliente(habilitado=True), _pdf_escaneado())

    assert response.status_code == 503
    assert response.json()["detail"] == "ocr_no_disponible"
    assert "spa" not in response.text


def test_con_la_verificacion_de_tesseract_agotada_responde_504(monkeypatch):
    _simular_tesseract(monkeypatch, error=subprocess.TimeoutExpired(cmd="tesseract", timeout=10))

    response = _post(_cliente(habilitado=True), _pdf_escaneado())

    assert response.status_code == 504
    assert response.json()["detail"] == "ocr_tiempo_excedido"


# --- Tope de OCR simultáneos ------------------------------------------------------------------------------------------


def test_pasado_el_tope_responde_503_al_instante_y_el_cupo_se_libera(monkeypatch, edelap):
    pdf = _pdf_escaneado()
    entra, sale = threading.Event(), threading.Event()
    llamadas: list[bytes] = []

    def ocr_bloqueado(contenido: bytes) -> ResultadoOcr:
        llamadas.append(contenido)
        entra.set()
        assert sale.wait(ESPERA_MAXIMA_S), "el test no liberó el OCR a tiempo"
        return ResultadoOcr(TEXTO_FACTURA_EDELAP, 87.5)

    monkeypatch.setattr(procesador_factura_ocr, "reconocer_pdf_clasificado", ocr_bloqueado)
    resultados: list[int] = []
    primero = threading.Thread(
        target=lambda: resultados.append(_post(_cliente(habilitado=True, max_concurrentes=1), pdf).status_code)
    )
    primero.start()
    try:
        assert entra.wait(ESPERA_MAXIMA_S), "el primer OCR no llegó a empezar"

        rechazada = _post(_cliente(habilitado=True, max_concurrentes=1), pdf)

        assert rechazada.status_code == 503
        assert rechazada.json()["detail"] == "ocr_no_disponible"
        assert len(llamadas) == 1  # la solicitud rechazada no llegó al OCR
    finally:
        sale.set()
        primero.join(ESPERA_MAXIMA_S)

    assert resultados == [200]
    # Terminado el primero, el cupo volvió a estar libre.
    segunda = _post(_cliente(habilitado=True, max_concurrentes=1), pdf)
    assert segunda.status_code == 200


def test_el_cupo_se_libera_cuando_el_ocr_falla(monkeypatch, edelap):
    pdf = _pdf_escaneado()
    ocr = _instalar_ocr(monkeypatch, OcrSimulado(error=OcrTiempoExcedidoError("tiempo")))
    cliente = _cliente(habilitado=True, max_concurrentes=1)

    assert _post(cliente, pdf).status_code == 504
    ocr.error = None
    ocr.texto = TEXTO_FACTURA_EDELAP

    assert _post(cliente, pdf).status_code == 200  # con tope 1, el fallo anterior no dejó el cupo ocupado
