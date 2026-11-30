"""src/infrastructure/ocr/texto_pdf_escaneado.py — texto de un PDF escaneado, a partir de sus bytes.

Orquesta los componentes del OCR que ya existen, sin agregar lógica propia: verifica Tesseract, rasteriza el PDF,
prepara cada página y reconoce su texto. Es el fallback para los PDF que no tienen capa de texto, que `pdfplumber`
no puede leer. `extraer_texto_pdf_escaneado` devuelve solo el texto; `reconocer_pdf_escaneado`, el texto y la
confianza media del OCR.

Los errores no se traducen: llegan tal como los lanzan los componentes (`OcrNoDisponibleError`,
`OcrTiempoExcedidoError` y `FacturaDistribuidoraIlegibleError`) y el router los mapea a 503, 504 y 422.

`crear_extractor_pdf_escaneado` envuelve esa función con un tope de OCR simultáneos en el proceso: cada OCR rasteriza
hasta 5 páginas y lanza Tesseract, así que sin tope varias solicitudes a la vez podrían agotar CPU y memoria.
"""

import logging
import threading
from collections.abc import Callable
from typing import Literal, overload

from PIL import Image

from src.domain.telemetria.exceptions import OcrNoDisponibleError
from src.infrastructure.ocr.extractor_texto_ocr import ResultadoOcr, extraer_texto_ocr, reconocer_texto_ocr
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina
from src.infrastructure.ocr.rasterizador_pdf import rasterizar_pdf
from src.infrastructure.ocr.verificador_tesseract import verificar_tesseract

logger = logging.getLogger(__name__)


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


# Un semáforo por tope, compartido por todo el proceso: la factory del router se invoca en cada solicitud. La creación
# va bajo un candado porque con `functools.cache` dos solicitudes simultáneas en el primer uso podían crear dos
# semáforos distintos y superar el tope mientras ambas estuvieran en curso.
_SEMAFOROS_DE_OCR: dict[int, threading.BoundedSemaphore] = {}
_CERROJO_SEMAFOROS_DE_OCR = threading.Lock()


def _semaforo_de_ocr(max_concurrentes: int) -> threading.BoundedSemaphore:
    """Devuelve el semáforo del tope indicado, creándolo una sola vez aunque lo pidan varios hilos a la vez."""
    with _CERROJO_SEMAFOROS_DE_OCR:
        semaforo = _SEMAFOROS_DE_OCR.get(max_concurrentes)
        if semaforo is None:
            semaforo = _SEMAFOROS_DE_OCR[max_concurrentes] = threading.BoundedSemaphore(max_concurrentes)
        return semaforo


def reiniciar_semaforos_de_ocr() -> None:
    """Descarta los semáforos creados. Solo para los tests: cada uno debe partir de un estado limpio."""
    with _CERROJO_SEMAFOROS_DE_OCR:
        _SEMAFOROS_DE_OCR.clear()


@overload
def crear_extractor_pdf_escaneado(
    max_concurrentes: int, *, detallado: Literal[False] = False
) -> Callable[[bytes], str]: ...


@overload
def crear_extractor_pdf_escaneado(
    max_concurrentes: int, *, detallado: Literal[True]
) -> Callable[[bytes], ResultadoOcr]: ...


def crear_extractor_pdf_escaneado(
    max_concurrentes: int, *, detallado: bool = False
) -> Callable[[bytes], str | ResultadoOcr]:
    """Devuelve el OCR de PDF escaneado con un tope de OCR simultáneos en este proceso.

    Por defecto entrega solo el texto para conservar la interfaz existente. Con `detallado=True` devuelve `ResultadoOcr`
    con la confianza media, sin cambiar el límite de concurrencia.

    Si el tope ya está ocupado, la llamada falla AL INSTANTE con `OcrNoDisponibleError` (el router responde 503), sin
    esperar ni encolar: así una ráfaga de PDF no ocupa los hilos del servidor esperando su turno. El cupo se libera
    siempre al terminar, con éxito o con cualquier excepción. Lanza `ValueError` si el tope es menor que 1.
    """
    extraer = reconocer_pdf_escaneado if detallado else extraer_texto_pdf_escaneado
    return _crear_extractor_con_limite(max_concurrentes, extraer)


def crear_extractor_pdf_clasificado(max_concurrentes: int) -> Callable[[bytes], ResultadoOcr | None]:
    """Devuelve extracción OCR por páginas con el mismo límite de concurrencia usado por el fallback anterior."""
    from src.infrastructure.ocr.procesador_factura_ocr import reconocer_pdf_clasificado

    return _crear_extractor_con_limite(max_concurrentes, reconocer_pdf_clasificado)


def _crear_extractor_con_limite[Resultado](
    max_concurrentes: int, extraer: Callable[[bytes], Resultado]
) -> Callable[[bytes], Resultado]:
    if max_concurrentes < 1:
        raise ValueError(f"max_concurrentes debe ser al menos 1, se recibió {max_concurrentes}.")
    semaforo = _semaforo_de_ocr(max_concurrentes)

    def extraer_con_limite(contenido_pdf: bytes) -> Resultado:
        if not semaforo.acquire(blocking=False):
            logger.warning("OCR rechazado: ya hay %d en curso (máximo %d).", max_concurrentes, max_concurrentes)
            raise OcrNoDisponibleError(
                f"El OCR está ocupado: ya hay {max_concurrentes} en curso (máximo de OCR simultáneos alcanzado)."
            )
        try:
            return extraer(contenido_pdf)
        finally:
            semaforo.release()

    return extraer_con_limite
