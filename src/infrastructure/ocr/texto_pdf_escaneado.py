"""src/infrastructure/ocr/texto_pdf_escaneado.py — texto de un PDF escaneado, a partir de sus bytes.

Orquesta los componentes del OCR que ya existen, sin agregar lógica propia: verifica Tesseract, rasteriza el PDF,
prepara cada página y reconoce su texto. Es el fallback para los PDF que no tienen capa de texto, que `pdfplumber`
no puede leer.

Los errores no se traducen: llegan tal como los lanzan los componentes (`OcrNoDisponibleError`,
`OcrTiempoExcedidoError` y `FacturaDistribuidoraIlegibleError`) y el router los mapea a 503, 504 y 422.
"""

from src.infrastructure.ocr.extractor_texto_ocr import extraer_texto_ocr
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina
from src.infrastructure.ocr.rasterizador_pdf import rasterizar_pdf
from src.infrastructure.ocr.verificador_tesseract import verificar_tesseract


def extraer_texto_pdf_escaneado(contenido_pdf: bytes) -> str:
    """Devuelve el texto reconocido por OCR en todas las páginas del PDF recibido como bytes.

    Verifica Tesseract ANTES de rasterizar, para no gastar CPU y memoria si el motor no está disponible.
    `extraer_texto_ocr` repite esa verificación (es una consulta barata); aquí solo importa el orden.
    """
    verificar_tesseract()
    paginas = rasterizar_pdf(contenido_pdf)
    return extraer_texto_ocr([preprocesar_pagina(pagina) for pagina in paginas])
