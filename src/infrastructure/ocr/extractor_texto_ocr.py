"""src/infrastructure/ocr/extractor_texto_ocr.py — extractor de texto por OCR para facturas escaneadas.

Por ahora el módulo contiene las piezas puras del extractor: la regla que decide cuándo el texto nativo de un
PDF no alcanza y hay que recurrir al OCR (`texto_nativo_es_insuficiente`), la reconstrucción de líneas a
partir de la salida de Tesseract (`_reconstruir_lineas`) y la validación mínima del texto que devuelve el OCR
(`_validar_resultado`). El extractor con Tesseract se agrega en las siguientes tareas.
"""

from collections.abc import Mapping, Sequence
from decimal import ROUND_DOWN, Decimal
from typing import Any

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError

# Mínimo de caracteres para confiar en el texto que `pdfplumber` extrae de un PDF. Es un valor inicial
# experimental (el de las pruebas de laboratorio), no una regla definitiva: debe calibrarse.
MIN_CARACTERES_TEXTO_NATIVO = 50

# Umbrales para aceptar el texto que devuelve el OCR. Son valores iniciales EXPERIMENTALES (provisionales):
# se eligieron con pruebas sobre facturas sintéticas y están PENDIENTES DE CALIBRAR con facturas reales.
# Son deliberadamente laxos: solo descartan resultados claramente insuficientes o sospechosos.
MIN_CARACTERES_OCR = 100  # una factura real tiene miles de caracteres: esto solo descarta lo casi vacío
MIN_PROPORCION_ALFANUMERICA = 0.5  # de los caracteres que no son blancos, mínimo que deben ser letras o dígitos
CONFIANZA_MINIMA_OCR = 60  # confianza media mínima de Tesseract, en una escala de 0 a 100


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


def _truncar_a_un_decimal(valor: Decimal) -> str:
    """Escribe el número con un decimal y coma decimal, TRUNCANDO en lugar de redondear.

    Se trunca para que un valor medido que está por debajo del mínimo nunca se muestre igual a él por culpa
    del redondeo (por ejemplo, 59,96 se escribe 59,9 y no 60,0). `Decimal` evita errores de coma flotante.
    """
    return str(valor.quantize(Decimal("0.1"), rounding=ROUND_DOWN)).replace(".", ",")


def _validar_resultado(
    texto: str,
    confianza_media: float,
    *,
    min_caracteres: int = MIN_CARACTERES_OCR,
    min_proporcion_alfanumerica: float = MIN_PROPORCION_ALFANUMERICA,
    confianza_minima: float = CONFIANZA_MINIMA_OCR,
) -> None:
    """Verifica que el texto devuelto por el OCR sea claramente utilizable; si no, lanza una excepción.

    Es una validación conservadora: que el texto pase NO significa que sea correcto (un dígito mal leído pasa
    todos los criterios); solo se descartan los resultados claramente insuficientes o sospechosos. Los criterios
    se evalúan en este orden y se informa solo el primero que falla:

    1. El texto no está vacío ni compuesto solo por blancos.
    2. Tiene al menos `min_caracteres` caracteres (sin contar los blancos de los bordes).
    3. Al menos `min_proporcion_alfanumerica` de sus caracteres que no son blancos son letras o dígitos
       (detecta el ruido, como una salida hecha de símbolos sueltos).
    4. La `confianza_media` de Tesseract (de 0 a 100) alcanza `confianza_minima`.

    Los valores por defecto son provisionales y están pendientes de calibrar con facturas reales.
    Si el resultado es válido no devuelve nada. Si no lo es, lanza `FacturaDistribuidoraIlegibleError` con un
    mensaje que incluye las métricas y los umbrales, pero nunca el texto reconocido (puede tener datos privados).
    Los números del mensaje usan coma decimal y el valor medido se trunca, no se redondea, para que nunca se
    muestre igual al mínimo cuando en realidad está por debajo.
    Lanza `ValueError` si algún parámetro o la `confianza_media` están fuera de rango (error de uso, no del
    documento); un `NaN` también se considera fuera de rango.
    """
    if min_caracteres < 1:
        raise ValueError(f"min_caracteres debe ser al menos 1, se recibió {min_caracteres}.")
    if not 0 < min_proporcion_alfanumerica <= 1:
        raise ValueError(
            f"min_proporcion_alfanumerica debe estar entre 0 y 1, se recibió {min_proporcion_alfanumerica}."
        )
    if not 0 <= confianza_minima <= 100:
        raise ValueError(f"confianza_minima debe estar entre 0 y 100, se recibió {confianza_minima}.")
    if not 0 <= confianza_media <= 100:
        raise ValueError(f"confianza_media debe estar entre 0 y 100, se recibió {confianza_media}.")

    sin_bordes = texto.strip()
    if not sin_bordes:
        raise FacturaDistribuidoraIlegibleError("El OCR no reconoció texto en el documento.")
    if len(sin_bordes) < min_caracteres:
        raise FacturaDistribuidoraIlegibleError(
            f"El OCR devolvió solo {len(sin_bordes)} caracteres (mínimo {min_caracteres})."
        )

    caracteres = [c for c in sin_bordes if not c.isspace()]  # no vacía: sin_bordes empieza con un no-blanco
    alfanumericos = sum(c.isalnum() for c in caracteres)
    proporcion = alfanumericos / len(caracteres)
    if proporcion < min_proporcion_alfanumerica:
        medida = _truncar_a_un_decimal(Decimal(alfanumericos * 100) / len(caracteres))
        minimo = f"{min_proporcion_alfanumerica * 100:g}".replace(".", ",")
        raise FacturaDistribuidoraIlegibleError(
            f"El texto del OCR parece ruido: solo el {medida} % de sus caracteres son letras o dígitos "
            f"(mínimo {minimo} %)."
        )

    if confianza_media < confianza_minima:
        medida = _truncar_a_un_decimal(Decimal(repr(confianza_media)))
        minimo = f"{confianza_minima:g}".replace(".", ",")
        raise FacturaDistribuidoraIlegibleError(f"El OCR tiene una confianza media de {medida} (mínima {minimo}).")
