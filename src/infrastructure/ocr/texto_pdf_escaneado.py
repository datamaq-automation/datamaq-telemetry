"""src/infrastructure/ocr/texto_pdf_escaneado.py — texto de un PDF escaneado, a partir de sus bytes.

Orquesta los componentes del OCR que ya existen, sin agregar lógica propia: verifica Tesseract, rasteriza el PDF,
prepara cada página y reconoce su texto. Es el fallback para los PDF que no tienen capa de texto, que `pdfplumber`
no puede leer. `extraer_texto_pdf_escaneado` devuelve solo el texto; `reconocer_pdf_escaneado`, el texto y la
confianza media del OCR.

Los errores no se traducen: llegan tal como los lanzan los componentes (`OcrNoDisponibleError`,
`OcrTiempoExcedidoError` y `FacturaDistribuidoraIlegibleError`) y el router los mapea a 503, 504 y 422.
"""

from PIL import Image

from src.infrastructure.ocr.extractor_texto_ocr import ResultadoOcr, extraer_texto_ocr, reconocer_texto_ocr
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina
from src.infrastructure.ocr.rasterizador_pdf import rasterizar_pdf
from src.infrastructure.ocr.verificador_tesseract import verificar_tesseract


def _paginas_preprocesadas(contenido_pdf: bytes) -> list[Image.Image]:
    """Verifica Tesseract, rasteriza el PDF y prepara cada página, en ese orden.

    Verifica Tesseract ANTES de rasterizar, para no gastar CPU y memoria si el motor no está disponible. El OCR repite
    esa verificación (es una consulta barata); aquí solo importa el orden.
    """
    verificar_tesseract()
    paginas = rasterizar_pdf(contenido_pdf)
    return [preprocesar_pagina(pagina) for pagina in paginas]


def extraer_texto_pdf_escaneado(contenido_pdf: bytes) -> str:
    """Devuelve el texto reconocido por OCR en todas las páginas del PDF recibido como bytes."""
    return extraer_texto_ocr(_paginas_preprocesadas(contenido_pdf))


def reconocer_pdf_escaneado(contenido_pdf: bytes) -> ResultadoOcr:
    """Como `extraer_texto_pdf_escaneado`, pero devuelve además la confianza media del OCR (`ResultadoOcr`).

    El texto es exactamente el mismo y los errores son los mismos: solo se conserva la confianza que la otra función
    descarta.
    """
    return reconocer_texto_ocr(_paginas_preprocesadas(contenido_pdf))
