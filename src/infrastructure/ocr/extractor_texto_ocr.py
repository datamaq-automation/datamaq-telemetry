"""src/infrastructure/ocr/extractor_texto_ocr.py — extractor de texto por OCR para facturas escaneadas.

Por ahora el módulo contiene las piezas puras del extractor: la regla que decide cuándo el texto nativo de un
PDF no alcanza y hay que recurrir al OCR (`texto_nativo_es_insuficiente`) y la reconstrucción de líneas a
partir de la salida de Tesseract (`_reconstruir_lineas`). El extractor con Tesseract se agrega en las
siguientes tareas.
"""

from collections.abc import Mapping, Sequence
from typing import Any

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


def _reconstruir_lineas(datos: Mapping[str, Sequence[Any]]) -> list[str]:
    """Arma las líneas de texto a partir del diccionario que devuelve `pytesseract.image_to_data`.

    Tesseract describe la página como una tabla con una fila por elemento (página, bloque, párrafo, línea y
    palabra). Solo las filas de palabras tienen texto; las demás vienen con el texto vacío. Las palabras de una
    misma línea comparten (`block_num`, `par_num`, `line_num`): `line_num` se reinicia en cada párrafo, así que
    por sí solo no alcanza para distinguir una línea de otra.

    Devuelve una cadena por línea, en el orden en que Tesseract entrega las filas (el de lectura), con las
    palabras separadas por un espacio. Se ignoran las filas sin texto. No se conserva el ancho de los espacios
    entre palabras (por ejemplo, entre las columnas de una tabla).

    Lanza `KeyError` si falta alguna columna y `ValueError` si las columnas tienen largos distintos: son datos
    mal formados y es mejor fallar que devolver un texto incompleto sin avisar.
    """
    columnas = zip(datos["text"], datos["block_num"], datos["par_num"], datos["line_num"], strict=True)
    lineas: dict[tuple[int, int, int], list[str]] = {}
    for texto, bloque, parrafo, linea in columnas:
        palabra = texto.strip()
        if palabra:
            lineas.setdefault((bloque, parrafo, linea), []).append(palabra)
    return [" ".join(palabras) for palabras in lineas.values()]
