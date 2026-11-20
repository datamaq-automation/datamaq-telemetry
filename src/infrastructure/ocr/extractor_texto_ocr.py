"""src/infrastructure/ocr/extractor_texto_ocr.py — extractor de texto por OCR para facturas escaneadas.

En esta etapa el módulo solo contiene la regla que decide cuándo el texto nativo de un PDF no alcanza y hay
que recurrir al OCR (`texto_nativo_es_insuficiente`). El extractor con Tesseract se agrega en las siguientes
tareas.
"""

# Mínimo de caracteres para confiar en el texto que `pdfplumber` extrae de un PDF. Es un valor inicial
# experimental (el de las pruebas de laboratorio), no una regla definitiva: debe calibrarse.
MIN_CARACTERES_TEXTO_NATIVO = 50


def texto_nativo_es_insuficiente(texto: str, min_caracteres: int = MIN_CARACTERES_TEXTO_NATIVO) -> bool:
    """Indica si el texto nativo de un PDF es tan escaso que conviene recurrir al OCR.

    Un PDF escaneado no tiene capa de texto: `pdfplumber` devuelve vacío o apenas unos saltos de línea.
    Se cuentan los caracteres sin los espacios y saltos de línea de los bordes.

    Devuelve `True` si hay menos de `min_caracteres` (hay que usar OCR) y `False` si alcanza.
    Lanza `ValueError` si `min_caracteres` es menor que 1: con 0 un texto vacío pasaría como suficiente.
    """
    if min_caracteres < 1:
        raise ValueError(f"min_caracteres debe ser al menos 1, se recibió {min_caracteres}.")
    return len(texto.strip()) < min_caracteres
