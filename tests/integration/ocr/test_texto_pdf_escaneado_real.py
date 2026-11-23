"""tests/integration/ocr/test_texto_pdf_escaneado_real.py — el fallback OCR de facturas con el Tesseract REAL.

Un PDF sintético que contiene solo una imagen (como un escaneo) atraviesa `extraer_texto_pdf_escaneado` y el
`ExtractorFacturaEnMemoria`, sin simulaciones. Se comprueba el recorrido (texto nativo vacío → OCR → parser) y no
el parseo completo de una factura: el texto que produce el OCR no tiene por qué reproducir el diseño de una
factura real de EDELAP, que es lo que esperan los regexes del parser.

Si `tesseract` no está en el PATH, el módulo se OMITE. Solo se usan imágenes sintéticas dibujadas con la fuente
que trae Pillow.
"""

import io
import re
import shutil

import pdfplumber
import pytest
from PIL import Image, ImageDraw, ImageFont

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.ocr.extractor_texto_ocr import CONFIANZA_MINIMA_OCR, ResultadoOcr
from src.infrastructure.ocr.texto_pdf_escaneado import extraer_texto_pdf_escaneado, reconocer_pdf_escaneado
from src.infrastructure.pdfplumber.extractor_factura_en_memoria import ExtractorFacturaEnMemoria

pytestmark = pytest.mark.skipif(
    shutil.which("tesseract") is None,
    reason="Tesseract no está instalado (no figura en el PATH): no se puede probar el fallback OCR con el motor real.",
)

LINEAS = (
    "FACTURA DE ENERGIA ELECTRICA",
    "Cliente numero 12345678 Periodo octubre 2026",
    "Potencia contratada 150 kW Potencia registrada 132 kW",
    "Total a pagar 1500 pesos vencimiento 15 de noviembre",
)
RECALL_MINIMO = 0.8


def _pdf_escaneado() -> bytes:
    """PDF de una página que contiene solo una imagen: no tiene texto nativo."""
    imagen = Image.new("RGB", (1700, 140 + 90 * len(LINEAS)), "white")
    lapiz = ImageDraw.Draw(imagen)
    fuente = ImageFont.load_default(size=40)
    for numero, linea in enumerate(LINEAS):
        lapiz.text((60, 60 + 90 * numero), linea, fill="black", font=fuente)
    contenido = io.BytesIO()
    imagen.save(contenido, format="PDF", resolution=200)
    return contenido.getvalue()


def _palabras(texto: str) -> list[str]:
    return re.findall(r"\w+", texto.lower())


def test_el_pdf_sintetico_no_tiene_texto_nativo():
    with pdfplumber.open(io.BytesIO(_pdf_escaneado())) as documento:
        assert not (documento.pages[0].extract_text() or "").strip()


def test_un_pdf_escaneado_se_reconoce_de_punta_a_punta():
    texto = extraer_texto_pdf_escaneado(_pdf_escaneado())

    esperadas = _palabras(" ".join(LINEAS))
    obtenidas = set(_palabras(texto))
    recall = sum(palabra in obtenidas for palabra in esperadas) / len(esperadas)
    assert recall >= RECALL_MINIMO, f"recall {recall:.2f} menor que {RECALL_MINIMO}"
    assert "12345678" in texto


def test_el_extractor_recurre_al_ocr_real_y_pasa_su_texto_al_parser():
    # El texto reconocido no es una factura de EDELAP: el parser lo rechaza por la distribuidora. Que el error sea
    # ese (y no "El PDF no contiene texto extraíble") demuestra que el texto del OCR llegó al parser.
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Distribuidora no soportada"):
        ExtractorFacturaEnMemoria().extraer(_pdf_escaneado())


# --- Origen y confianza (Step 6.3), con el motor real ---------------------------------------------------------------


def test_la_funcion_detallada_devuelve_el_texto_y_una_confianza_media_real():
    resultado = reconocer_pdf_escaneado(_pdf_escaneado())

    assert isinstance(resultado, ResultadoOcr)
    assert "12345678" in resultado.texto
    assert CONFIANZA_MINIMA_OCR <= resultado.confianza_media <= 100  # ya pasó la validación de calidad del OCR


def test_el_texto_de_la_funcion_detallada_es_el_mismo_que_el_de_la_que_devuelve_str():
    pdf = _pdf_escaneado()

    assert reconocer_pdf_escaneado(pdf).texto == extraer_texto_pdf_escaneado(pdf)


def test_el_extractor_informa_ocr_y_la_confianza_del_motor_real_para_un_escaneo():
    obtenido = ExtractorFacturaEnMemoria()._obtener_texto(_pdf_escaneado())

    assert obtenido.metodo == "ocr"
    assert obtenido.confianza_media_ocr is not None
    assert CONFIANZA_MINIMA_OCR <= obtenido.confianza_media_ocr <= 100
    assert "12345678" in obtenido.texto
