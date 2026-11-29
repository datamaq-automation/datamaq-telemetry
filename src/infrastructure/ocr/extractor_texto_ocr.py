"""src/infrastructure/ocr/extractor_texto_ocr.py — extractor de texto por OCR para facturas escaneadas.

Contiene la regla que decide cuándo el texto nativo de un PDF no alcanza y hay que recurrir al OCR
(`texto_nativo_es_insuficiente`) y el extractor que ejecuta Tesseract sobre páginas ya preparadas
(`reconocer_texto_ocr`, que devuelve el texto y la confianza media en un `ResultadoOcr`; `extraer_texto_ocr` es su
envoltorio que devuelve solo el texto). Este se apoya en tres piezas internas: la reconstrucción de líneas a partir de la salida
de Tesseract (`_reconstruir_lineas`), el cálculo de la confianza media y la validación mínima del texto
(`_validar_resultado`). La rasterización y el preprocesado de las páginas se hacen antes, en sus propios módulos.

`reconocer_palabras` ejecuta el mismo reconocimiento sobre una página pero devuelve las palabras con su caja
(`palabras_ocr.PalabraOcr`), para quien necesite ubicar regiones (`localizador_regiones`).
"""

import logging
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from typing import Any

import pytesseract
from PIL import Image

from src.domain.telemetria.exceptions import (
    FacturaDistribuidoraIlegibleError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
)
from src.infrastructure.ocr.palabras_ocr import PalabraOcr, palabras_desde_datos
from src.infrastructure.ocr.verificador_tesseract import IDIOMA_POR_DEFECTO, verificar_tesseract

logger = logging.getLogger(__name__)

# Mínimo de caracteres para confiar en el texto que `pdfplumber` extrae de un PDF. Es un valor inicial
# experimental (el de las pruebas de laboratorio), no una regla definitiva: debe calibrarse.
MIN_CARACTERES_TEXTO_NATIVO = 50

# Umbrales para aceptar el texto que devuelve el OCR. Son valores iniciales EXPERIMENTALES (provisionales):
# se eligieron con pruebas sobre facturas sintéticas y están PENDIENTES DE CALIBRAR con facturas reales.
# Son deliberadamente laxos: solo descartan resultados claramente insuficientes o sospechosos.
MIN_CARACTERES_OCR = 100  # una factura real tiene miles de caracteres: esto solo descarta lo casi vacío
MIN_PROPORCION_ALFANUMERICA = 0.5  # de los caracteres que no son blancos, mínimo que deben ser letras o dígitos
CONFIANZA_MINIMA_OCR = 60  # confianza media mínima de Tesseract, en una escala de 0 a 100

# Tiempos máximos del OCR. Son valores iniciales PROVISIONALES, pendientes de medir con facturas reales: el
# tope por página protege de un cuelgue de Tesseract y el total acota lo que puede tardar un documento.
TIMEOUT_PAGINA_S = 30
TIMEOUT_TOTAL_S = 60

_MENSAJE_TIMEOUT_PYTESSERACT = "Tesseract process timeout"  # `pytesseract` lo lanza como un RuntimeError genérico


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


def _confianzas_de_palabras(datos: Mapping[str, Sequence[Any]]) -> list[float]:
    """Confianza (0 a 100) de cada palabra reconocida; las filas estructurales (sin texto, conf -1) no cuentan."""
    columnas = zip(datos["text"], datos["conf"], strict=True)
    return [float(conf) for texto, conf in columnas if texto.strip() and float(conf) >= 0]


def _reconocer_pagina(
    imagen: Image.Image,
    idioma: str,
    timeout_s: float,
    numero: int,
    mensaje_timeout: str,
    configuracion: str = "",
) -> Mapping[str, Sequence[Any]]:
    """Ejecuta Tesseract sobre una página y traduce sus fallos a excepciones de dominio con mensajes operativos.

    `mensaje_timeout` es el texto de `OcrTiempoExcedidoError` si se agota `timeout_s`: lo arma quien llama porque
    solo él sabe si el límite que rigió fue el de la página o el del total.

    `configuracion` son opciones extra de la línea de comandos de Tesseract (por ejemplo `--psm 7`). Si está vacía
    (el valor por defecto) no se pasa nada y el comportamiento es el de siempre.
    """
    opciones: dict[str, Any] = {"config": configuracion} if configuracion else {}
    try:
        # `pytesseract` anota `timeout` como int, pero lo pasa tal cual a `subprocess`, que admite fracciones de segundo.
        return pytesseract.image_to_data(
            imagen,
            lang=idioma,
            output_type=pytesseract.Output.DICT,
            timeout=timeout_s,  # type: ignore[arg-type]
            **opciones,
        )
    except pytesseract.TesseractError as e:
        raise OcrNoDisponibleError(
            f"Tesseract falló al procesar la página {numero} (código de salida {e.status})."
        ) from e
    except RuntimeError as e:
        if str(e) != _MENSAJE_TIMEOUT_PYTESSERACT:
            raise
        raise OcrTiempoExcedidoError(mensaje_timeout) from e
    except OSError as e:  # incluye "Tesseract no encontrado" y "sin soporte TSV" de pytesseract
        raise OcrNoDisponibleError(f"No se pudo ejecutar Tesseract (error del sistema: {type(e).__name__}).") from e
    except SystemExit as e:
        # `image_to_data` consulta la versión de Tesseract y, si no la entiende o es anterior a la 3.05, termina el
        # proceso con `SystemExit`. Aquí se traduce, sin copiar la versión, para que no cierre el servidor.
        raise OcrNoDisponibleError("Tesseract devolvió una versión no soportada o ilegible.") from e


@dataclass(frozen=True)
class ResultadoOcr:
    """El texto que reconoció el OCR y la confianza media de Tesseract sobre las palabras que lo forman.

    `confianza_media` (de 0 a 100) es el promedio de la confianza que Tesseract informa para cada palabra de todas las
    páginas. Es una estimación del motor sobre su propia lectura: no es la probabilidad de que el texto, ni ningún campo
    de la factura, esté bien interpretado. Un resultado que llega acá ya pasó `_validar_resultado`, así que es al menos
    `CONFIANZA_MINIMA_OCR`.
    """

    texto: str
    confianza_media: float


def extraer_texto_ocr(
    paginas: Sequence[Image.Image],
    *,
    idioma: str = IDIOMA_POR_DEFECTO,
    timeout_pagina_s: float = TIMEOUT_PAGINA_S,
    timeout_total_s: float = TIMEOUT_TOTAL_S,
) -> str:
    """Reconoce con Tesseract el texto de las `paginas` y lo devuelve como `str`. Ver `reconocer_texto_ocr`.

    Es un envoltorio de `reconocer_texto_ocr` que descarta la confianza: mismo comportamiento y mismos errores.
    """
    return reconocer_texto_ocr(
        paginas, idioma=idioma, timeout_pagina_s=timeout_pagina_s, timeout_total_s=timeout_total_s
    ).texto


def reconocer_texto_ocr(
    paginas: Sequence[Image.Image],
    *,
    idioma: str = IDIOMA_POR_DEFECTO,
    timeout_pagina_s: float = TIMEOUT_PAGINA_S,
    timeout_total_s: float = TIMEOUT_TOTAL_S,
) -> ResultadoOcr:
    """Reconoce con Tesseract el texto de las `paginas` (ya rasterizadas y preprocesadas) y devuelve texto y confianza.

    Pasos: comprueba que Tesseract y el `idioma` estén disponibles, reconoce cada página, reconstruye las líneas
    (`_reconstruir_lineas`), calcula la confianza media de todas las palabras reconocidas y valida el resultado
    (`_validar_resultado`). El texto tiene una línea por renglón, separadas por un salto de línea, con las páginas en
    orden.

    Cada página tiene un tope de `timeout_pagina_s` y todo el documento uno de `timeout_total_s`: a cada página
    se le da el menor entre su tope y lo que queda del total. La verificación previa de Tesseract no cuenta.

    Lanza `OcrNoDisponibleError` (Tesseract o idioma no disponibles, versión de Tesseract ilegible o fallo del
    proceso), `OcrTiempoExcedidoError` (se agotó algún tiempo) y `FacturaDistribuidoraIlegibleError` (el texto no pasa la validación). Lanza
    `ValueError` si no hay páginas o los tiempos son inválidos (error de uso). Los logs y los mensajes de error
    contienen solo métricas: nunca el texto reconocido, que puede tener datos privados.
    """
    if not paginas:
        raise ValueError("paginas no puede estar vacío.")
    for nombre, valor in (("timeout_pagina_s", timeout_pagina_s), ("timeout_total_s", timeout_total_s)):
        if not (math.isfinite(valor) and valor > 0):
            raise ValueError(f"{nombre} debe ser un número finito mayor que 0, se recibió {valor}.")

    verificar_tesseract(idioma)

    inicio = time.monotonic()
    lineas: list[str] = []
    confianzas: list[float] = []
    for numero, imagen in enumerate(paginas, start=1):
        restante = timeout_total_s - (time.monotonic() - inicio)
        if restante <= 0:
            raise OcrTiempoExcedidoError(
                f"El OCR superó el tiempo total máximo de {timeout_total_s:g} s antes de procesar la página {numero}."
            )
        if restante < timeout_pagina_s:  # rige lo que queda del total, no el tope de la página
            mensaje_timeout = f"El OCR superó el tiempo total máximo de {timeout_total_s:g} s en la página {numero}."
        else:
            mensaje_timeout = f"El OCR de la página {numero} superó el tiempo máximo de {timeout_pagina_s:g} s."
        datos = _reconocer_pagina(imagen, idioma, min(timeout_pagina_s, restante), numero, mensaje_timeout)
        lineas.extend(_reconstruir_lineas(datos))
        confianzas.extend(_confianzas_de_palabras(datos))

    texto = "\n".join(lineas)
    # Sin palabras reconocidas no hay confianza que promediar: 0 deja que _validar_resultado informe "sin texto".
    confianza_media = sum(confianzas) / len(confianzas) if confianzas else 0.0
    _validar_resultado(texto, confianza_media)
    logger.info(
        "OCR completado: paginas=%d palabras=%d caracteres=%d confianza_media=%.1f duracion_s=%.2f",
        len(paginas),
        len(confianzas),
        len(texto),
        confianza_media,
        time.monotonic() - inicio,
    )
    return ResultadoOcr(texto=texto, confianza_media=confianza_media)


def validar_timeout(timeout_s: float) -> None:
    """Lanza `ValueError` si `timeout_s` no es un número finito mayor que 0 (error de uso)."""
    if not (math.isfinite(timeout_s) and timeout_s > 0):
        raise ValueError(f"timeout_s debe ser un número finito mayor que 0, se recibió {timeout_s}.")


def reconocer_palabras(
    imagen: Image.Image,
    *,
    idioma: str = IDIOMA_POR_DEFECTO,
    timeout_s: float = TIMEOUT_PAGINA_S,
    configuracion: str = "",
    verificar: bool = True,
) -> list[PalabraOcr]:
    """Reconoce con Tesseract UNA página y devuelve sus palabras con la caja de cada una, en orden de lectura.

    Es la contraparte de `extraer_texto_ocr` para quien necesita la geometría: ejecuta Tesseract con las mismas
    verificaciones, el mismo tope de tiempo y la misma traducción de errores (`OcrNoDisponibleError` y
    `OcrTiempoExcedidoError`), pero no valida la calidad del texto ni lo une en líneas. Las cajas están en
    píxeles de la `imagen` recibida. No registra el texto reconocido, que puede tener datos privados.

    `configuracion` son opciones extra de Tesseract (por ejemplo `--psm 7`); vacía por defecto, y entonces no se
    pasa nada. Es una cadena de la línea de comandos: solo debe armarla código propio, nunca venir de una entrada
    externa.

    Por defecto verifica Tesseract y el idioma antes de ejecutar (una consulta de unos 10 ms). Quien lee muchos
    recortes seguidos puede verificar una vez con `verificar_tesseract` y pasar `verificar=False`; si Tesseract
    faltara, el fallo igual se traduce a `OcrNoDisponibleError` al ejecutarlo.

    Lanza `ValueError` si `timeout_s` no es un número finito mayor que 0 (error de uso).
    """
    validar_timeout(timeout_s)
    if verificar:
        verificar_tesseract(idioma)
    mensaje_timeout = f"El OCR de la página superó el tiempo máximo de {timeout_s:g} s."
    return palabras_desde_datos(_reconocer_pagina(imagen, idioma, timeout_s, 1, mensaje_timeout, configuracion))


def _validar_parametros_palabras_ocr(
    paginas: Sequence[Image.Image],
    dpi: float,
    numeros_paginas: Sequence[int] | None,
    timeout_pagina_s: float,
    timeout_total_s: float,
) -> tuple[list[int], float]:
    """Valida los parámetros y prepara los números de página y la conversión."""
    if not paginas:
        raise ValueError("paginas no puede estar vacío.")
    if not math.isfinite(dpi) or dpi <= 0:
        raise ValueError(f"dpi debe ser un número finito mayor que 0, se recibió {dpi}.")

    for nombre, valor in (
        ("timeout_pagina_s", timeout_pagina_s),
        ("timeout_total_s", timeout_total_s),
    ):
        if not (math.isfinite(valor) and valor > 0):
            raise ValueError(f"{nombre} debe ser un número finito mayor que 0, se recibió {valor}.")

    numeros = list(range(1, len(paginas) + 1)) if numeros_paginas is None else list(numeros_paginas)
    if len(numeros) != len(paginas):
        raise ValueError("Debe indicarse un número de página por cada imagen.")
    if any(not isinstance(numero, int) or isinstance(numero, bool) or numero < 1 for numero in numeros):
        raise ValueError("Los números de página deben ser enteros positivos.")
    if len(set(numeros)) != len(numeros):
        raise ValueError("Los números de página no pueden repetirse.")

    return numeros, 72 / dpi


def _extraer_palabras_de_pagina_ocr(
    imagen: Image.Image,
    numero: int,
    idioma: str,
    timeout: float,
    mensaje_timeout: str,
    factor_conversion: float,
) -> tuple[list[dict[str, Any]], list[str], list[float]]:
    """Reconoce una página y convierte sus palabras a coordenadas PDF."""
    datos = _reconocer_pagina(imagen, idioma, timeout, numero, mensaje_timeout)
    lineas = _reconstruir_lineas(datos)
    confianzas = _confianzas_de_palabras(datos)
    palabras = []

    columnas = zip(
        datos["text"],
        datos["left"],
        datos["top"],
        datos["width"],
        datos["height"],
        datos["conf"],
        datos["block_num"],
        datos["par_num"],
        datos["line_num"],
        strict=True,
    )

    for texto, izquierda, arriba, ancho, alto, confianza, bloque, parrafo, linea in columnas:
        palabra = texto.strip()
        confianza = float(confianza)
        if not palabra or confianza < 0:
            continue

        x0 = float(izquierda) * factor_conversion
        top = float(arriba) * factor_conversion
        width = float(ancho) * factor_conversion
        height = float(alto) * factor_conversion

        palabras.append(
            {
                "text": palabra,
                "x0": x0,
                "top": top,
                "x1": x0 + width,
                "bottom": top + height,
                "width": width,
                "height": height,
                "conf": confianza,
                "page_num": numero,
                "block_num": int(bloque),
                "par_num": int(parrafo),
                "line_num": int(linea),
            }
        )

    return palabras, lineas, confianzas


def extraer_palabras_ocr(
    paginas: Sequence[Image.Image],
    *,
    dpi: float = 300,
    numeros_paginas: Sequence[int] | None = None,
    idioma: str = IDIOMA_POR_DEFECTO,
    timeout_pagina_s: float = TIMEOUT_PAGINA_S,
    timeout_total_s: float = TIMEOUT_TOTAL_S,
) -> list[dict[str, Any]]:
    """Extrae palabras OCR con coordenadas y estructura de líneas."""
    numeros, factor_conversion = _validar_parametros_palabras_ocr(
        paginas, dpi, numeros_paginas, timeout_pagina_s, timeout_total_s
    )
    verificar_tesseract(idioma)

    inicio = time.monotonic()
    palabras_resultado = []
    lineas = []
    confianzas = []

    for imagen, numero in zip(paginas, numeros, strict=True):
        restante = timeout_total_s - (time.monotonic() - inicio)
        if restante <= 0:
            raise OcrTiempoExcedidoError(
                f"El OCR superó el tiempo total máximo de {timeout_total_s:g} s antes de procesar la página {numero}."
            )

        if restante < timeout_pagina_s:
            mensaje_timeout = f"El OCR superó el tiempo total máximo de {timeout_total_s:g} s en la página {numero}."
        else:
            mensaje_timeout = f"El OCR de la página {numero} superó el tiempo máximo de {timeout_pagina_s:g} s."

        palabras, texto_lineas, confianza_pagina = _extraer_palabras_de_pagina_ocr(
            imagen,
            numero,
            idioma,
            min(timeout_pagina_s, restante),
            mensaje_timeout,
            factor_conversion,
        )
        palabras_resultado.extend(palabras)
        lineas.extend(texto_lineas)
        confianzas.extend(confianza_pagina)

    texto = "\n".join(lineas)
    confianza_media = sum(confianzas) / len(confianzas) if confianzas else 0.0
    _validar_resultado(texto, confianza_media)

    logger.info(
        "OCR estructurado completado: paginas=%d palabras=%d caracteres=%d confianza_media=%.1f duracion_s=%.2f",
        len(paginas),
        len(palabras_resultado),
        len(texto),
        confianza_media,
        time.monotonic() - inicio,
    )
    return palabras_resultado
