"""tests/integration/facturas/test_parseo_factura_ocr_e2e.py — Tests de integración E2E del fallback OCR.

Valida el flujo de parseo de facturas PDF:
1. Factura con texto nativo -> extrae por texto nativo sin invocar Tesseract.
2. Factura escaneada (imagen) -> activa fallback de OCR y propone campos para validación con advertencia humana obligatoria.
"""

import io
import shutil
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from src.application.use_cases.parsear_factura_pdf import (
    ADVERTENCIA_CONFIRMACION_HUMANA_OCR,
    ParsearFacturaPdfUseCase,
)
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.ocr.extractor_factura_ocr import ExtractorFacturaOcr
from src.infrastructure.pdfplumber.extractor_factura_en_memoria import (
    ExtractorFacturaEnMemoria,
)

_TIENE_TESSERACT = shutil.which("tesseract") is not None

TEXTO_OCR_SIMULADO_COOPERATIVA = """
COOPERATIVA ELECTRICA LOS CONSTITUYENTES
Periodo: 2026-10 Factura N: 98765-43
Potencia contratada: 250 kW Potencia registrada: 210 kW
Energia activa: 75000 kWh
Total a pagar: $ 4.500.000,00
"""


def _generar_pdf_edelap_nativo() -> bytes:
    """Genera un PDF sintético con texto vectorial nativo de factura EDELAP."""
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    c.setFont("Helvetica", 10)
    lineas = [
        "EMPRESA DISTRIBUIDORA LA PLATA - EDELAP S.A.",
        "Período: 202411 Nº de factura: 123456-1",
        "Transporte Punta: 500.000 Transporte Fuera Punta: 450.000",
        "Potencia punta 605 583 1.800 1049 R",
        "Potencia resto 605 583 1.800 800 R",
        "Potencia valle 605 583 1.800 750 R",
        "Tipo de tarifa: T3",
        "Días: 30",
        "Energía Activa: 150000 kWh",
        "Vencimientos Recargo 1º 10/12/2024 21.031.736,78",
    ]
    y = 750
    for linea in lineas:
        c.drawString(50, y, linea)
        y -= 25
    c.save()
    return buffer.getvalue()


def _generar_pdf_escaneado_imagen() -> bytes:
    """Genera un PDF sintético que contiene solo una imagen rasterizada (sin capa de texto)."""
    imagen = Image.new("RGB", (1700, 800), "white")
    draw = ImageDraw.Draw(imagen)
    fuente = ImageFont.load_default(size=36)
    lineas = [
        "COOPERATIVA ELECTRICA LOS CONSTITUYENTES",
        "Periodo: 2026-10 Factura N: 98765-43",
        "Potencia contratada: 250 kW Potencia registrada: 210 kW",
        "Energia activa: 75000 kWh",
        "Total a pagar: $ 4.500.000,00",
    ]
    y = 60
    for linea in lineas:
        draw.text((60, y), linea, fill="black", font=fuente)
        y += 90

    buffer = io.BytesIO()
    imagen.save(buffer, format="PDF", resolution=200)
    return buffer.getvalue()


def test_factura_nativa_extrae_sin_invocar_tesseract():
    """Valida que una factura con texto nativo extrae directamente y no activa OCR."""
    pdf_nativo = _generar_pdf_edelap_nativo()
    extractor_nativo = ExtractorFacturaEnMemoria()
    extractor_ocr = ExtractorFacturaOcr()

    use_case = ParsearFacturaPdfUseCase(
        extractor=extractor_nativo,
        extractor_ocr=extractor_ocr,
    )

    with patch.object(extractor_ocr, "extraer") as mock_ocr:
        resultado = use_case.ejecutar(pdf_nativo)

        # Debe extraer nativamente
        assert resultado.distribuidora == "EDELAP"
        assert resultado.periodo == "2024-11"
        assert resultado.total_a_pagar_ars == 21031736.78
        assert resultado.origen_extraccion == "nativo"
        assert resultado.advertencia is None

        # OCR nunca debe haber sido invocado
        mock_ocr.assert_not_called()


def test_factura_escaneada_activa_fallback_ocr_y_propone_campos():
    """Valida que una factura escaneada activa fallback OCR y propone campos con advertencia."""
    pdf_escaneado = _generar_pdf_escaneado_imagen()
    extractor_nativo = ExtractorFacturaEnMemoria()
    extractor_ocr = ExtractorFacturaOcr()

    use_case = ParsearFacturaPdfUseCase(
        extractor=extractor_nativo,
        extractor_ocr=extractor_ocr,
    )

    # Si tesseract no está instalado en el host local, simular salida OCR
    if not _TIENE_TESSERACT:
        with patch(
            "src.infrastructure.ocr.extractor_factura_ocr.extraer_texto_ocr",
            return_value=TEXTO_OCR_SIMULADO_COOPERATIVA,
        ):
            resultado = use_case.ejecutar(pdf_escaneado)
    else:
        resultado = use_case.ejecutar(pdf_escaneado)

    # Validar metadatos y advertencia de confirmación humana
    assert resultado.origen_extraccion == "ocr"
    assert resultado.advertencia == ADVERTENCIA_CONFIRMACION_HUMANA_OCR

    # Validar campos propuestos por OCR
    assert resultado.distribuidora == "COOPERATIVA"
    assert resultado.periodo == "2026-10"
    assert resultado.numero_factura == "98765-43"
    assert resultado.total_a_pagar_ars == 4500000.0
    assert resultado.potencia_contratada_punta_kw == 250.0
    assert resultado.potencia_registrada_punta_kw == 210.0
    assert resultado.energia_registrada_activa_kwh == 75000.0


def test_api_parsear_pdf_e2e_nativo_y_fallback_ocr():
    """Valida el endpoint HTTP POST /api/v1/facturas/parsear-pdf con ambos tipos de factura."""
    app = create_app()
    client = TestClient(app)

    pdf_nativo = _generar_pdf_edelap_nativo()
    pdf_escaneado = _generar_pdf_escaneado_imagen()

    # 1. Caso nativo
    res_nativo = client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("factura_edelap.pdf", pdf_nativo, "application/pdf")},
    )
    assert res_nativo.status_code == 200
    datos_nativo = res_nativo.json()
    assert datos_nativo["distribuidora"] == "EDELAP"
    assert datos_nativo["origenExtraccion"] == "nativo"
    assert datos_nativo.get("advertencia") is None

    # 2. Caso escaneado (con fallback OCR)
    if not _TIENE_TESSERACT:
        with patch(
            "src.infrastructure.ocr.extractor_factura_ocr.extraer_texto_ocr",
            return_value=TEXTO_OCR_SIMULADO_COOPERATIVA,
        ):
            res_ocr = client.post(
                "/api/v1/facturas/parsear-pdf",
                files={"file": ("factura_escaneada.pdf", pdf_escaneado, "application/pdf")},
            )
    else:
        res_ocr = client.post(
            "/api/v1/facturas/parsear-pdf",
            files={"file": ("factura_escaneada.pdf", pdf_escaneado, "application/pdf")},
        )

    assert res_ocr.status_code == 200
    datos_ocr = res_ocr.json()
    assert datos_ocr["distribuidora"] == "COOPERATIVA"
    assert datos_ocr["origenExtraccion"] == "ocr"
    assert datos_ocr["advertencia"] == ADVERTENCIA_CONFIRMACION_HUMANA_OCR
    assert datos_ocr["totalAPagarArs"] == 4500000.0
