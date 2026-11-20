"""src/infrastructure/ocr/rasterizador_pdf.py — convierte un PDF recibido en bytes en imágenes PIL, en memoria.

Un PDF escaneado no tiene texto: cada página es una imagen. Para poder leerla con OCR primero hay que
"rasterizar" cada página, es decir, dibujarla como una imagen de píxeles. Este módulo lo hace con `pypdfium2`
(ya instalado como dependencia de `pdfplumber`), sin archivos temporales y sin Poppler.

Es independiente de la distribuidora: solo recibe bytes y devuelve imágenes.
"""

import threading

import pypdfium2 as pdfium
from PIL import Image

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError

DPI_POR_DEFECTO = 300  # resolución habitual para OCR de texto impreso
MAX_PAGINAS_POR_DEFECTO = 5  # una factura tiene pocas páginas; el tope acota CPU y memoria
DPI_MAXIMO = 600  # más que esto no mejora el OCR y dispara el consumo de memoria

# Un PDF mide sus páginas en "puntos": 1 pulgada = 72 puntos. Por eso escala = dpi / 72.
_PUNTOS_POR_PULGADA = 72

# Tope de píxeles por página (40 megapíxeles, unos 120 MB en RGB). Una A4 a 600 DPI ocupa ~35 MP.
# Evita que un PDF con una página gigantesca agote la memoria del servidor.
_MAX_PIXELES_POR_PAGINA = 40_000_000

# La documentación de pypdfium2 advierte que PDFium NO es seguro entre hilos (thread-safe).
# El candado hace que solo un hilo a la vez use PDFium dentro de este proceso.
_CERROJO_PDFIUM = threading.Lock()


def rasterizar_pdf(
    contenido_pdf: bytes,
    dpi: int = DPI_POR_DEFECTO,
    max_paginas: int = MAX_PAGINAS_POR_DEFECTO,
) -> list[Image.Image]:
    """Convierte cada página de un PDF (recibido como bytes) en una imagen PIL en modo RGB.

    Todo ocurre en memoria. Los recursos de PDFium (documento, páginas y mapas de bits) se liberan antes de
    devolver; las imágenes devueltas son copias independientes y se pueden usar con tranquilidad.

    - `dpi`: resolución de la imagen (puntos por pulgada), de 1 a `DPI_MAXIMO`.
    - `max_paginas`: cantidad máxima de páginas que se aceptan. Si el PDF tiene más, se rechaza completo:
      no se procesa solo una parte, porque un resultado parcial silencioso podría ocultar datos.

    Lanza `FacturaDistribuidoraIlegibleError` si el PDF está vacío, no se puede abrir, no tiene páginas,
    supera `max_paginas` o tiene una página demasiado grande. Lanza `ValueError` si `dpi` o `max_paginas`
    son inválidos (es un error de uso del programador, no un problema del documento).
    """
    if not 1 <= dpi <= DPI_MAXIMO:
        raise ValueError(f"dpi debe estar entre 1 y {DPI_MAXIMO}, se recibió {dpi}.")
    if max_paginas < 1:
        raise ValueError(f"max_paginas debe ser al menos 1, se recibió {max_paginas}.")
    if not contenido_pdf:
        raise FacturaDistribuidoraIlegibleError("El archivo PDF está vacío.")

    escala = dpi / _PUNTOS_POR_PULGADA
    with _CERROJO_PDFIUM:
        try:
            with pdfium.PdfDocument(contenido_pdf) as documento:
                _validar_cantidad_de_paginas(len(documento), max_paginas)
                return [_renderizar_pagina(documento[indice], escala, dpi) for indice in range(len(documento))]
        except pdfium.PdfiumError as e:
            raise FacturaDistribuidoraIlegibleError(f"No se pudo abrir o leer el PDF para OCR: {e}") from e


def rasterizar_paginas_pdf(
    contenido_pdf: bytes,
    indices_paginas: list[int],
    dpi: int = DPI_POR_DEFECTO,
    max_paginas: int = MAX_PAGINAS_POR_DEFECTO,
) -> dict[int, Image.Image]:
    """Rasteriza únicamente las páginas seleccionadas y conserva sus índices originales.

    Los índices son base cero: 0 representa la primera página del PDF.
    El límite se aplica a la cantidad de páginas seleccionadas, no al total del documento.

    Devuelve un diccionario cuya clave es el índice original de cada página.
    """
    if not 1 <= dpi <= DPI_MAXIMO:
        raise ValueError(f"dpi debe estar entre 1 y {DPI_MAXIMO}, se recibió {dpi}.")
    if max_paginas < 1:
        raise ValueError(f"max_paginas debe ser al menos 1, se recibió {max_paginas}.")
    if not contenido_pdf:
        raise FacturaDistribuidoraIlegibleError("El archivo PDF está vacío.")

    if len(indices_paginas) > max_paginas:
        raise FacturaDistribuidoraIlegibleError(
            f"Se solicitaron {len(indices_paginas)} páginas para OCR "
            f"y el límite es {max_paginas}."
        )

    if any(not isinstance(indice, int) or isinstance(indice, bool) for indice in indices_paginas):
        raise ValueError("Los índices de página deben ser números enteros.")

    if len(set(indices_paginas)) != len(indices_paginas):
        raise ValueError("La lista de páginas contiene índices duplicados.")

    if any(indice < 0 for indice in indices_paginas):
        raise ValueError("Los índices de página no pueden ser negativos.")

    if not indices_paginas:
        return {}

    escala = dpi / _PUNTOS_POR_PULGADA

    with _CERROJO_PDFIUM:
        try:
            with pdfium.PdfDocument(contenido_pdf) as documento:
                cantidad_paginas = len(documento)

                if cantidad_paginas == 0:
                    raise FacturaDistribuidoraIlegibleError("El PDF no tiene páginas.")

                if any(indice >= cantidad_paginas for indice in indices_paginas):
                    raise ValueError(
                        f"El PDF tiene {cantidad_paginas} páginas; "
                        "se solicitó un índice fuera de rango."
                    )

                return {
                    indice: _renderizar_pagina(documento[indice], escala, dpi)
                    for indice in indices_paginas
                }
        except pdfium.PdfiumError as e:
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudo abrir o leer el PDF para OCR: {e}"
            ) from e

def _validar_cantidad_de_paginas(cantidad: int, max_paginas: int) -> None:
    """Se valida ANTES de renderizar nada, para no gastar memoria en un PDF que se va a rechazar."""
    if cantidad == 0:
        raise FacturaDistribuidoraIlegibleError("El PDF no tiene páginas.")
    if cantidad > max_paginas:
        raise FacturaDistribuidoraIlegibleError(
            f"El PDF tiene {cantidad} páginas y el límite para OCR es {max_paginas}."
        )


def _renderizar_pagina(pagina: pdfium.PdfPage, escala: float, dpi: int) -> Image.Image:
    """Dibuja una página como imagen PIL y libera sus recursos de PDFium, pase lo que pase."""
    try:
        ancho_pt, alto_pt = pagina.get_size()
        pixeles = (ancho_pt * escala) * (alto_pt * escala)
        if pixeles > _MAX_PIXELES_POR_PAGINA:
            raise FacturaDistribuidoraIlegibleError(
                f"La página del PDF es demasiado grande para OCR a {dpi} DPI "
                f"({pixeles / 1_000_000:.0f} megapíxeles; el máximo es {_MAX_PIXELES_POR_PAGINA // 1_000_000})."
            )
        # pypdfium2 documenta `scale (float)` pero no lo anota (`scale = 1`), así que pyright infiere int.
        mapa_de_bits = pagina.render(scale=escala)  # type: ignore[arg-type]
        try:
            return mapa_de_bits.to_pil()  # copia independiente del buffer de PDFium
        finally:
            mapa_de_bits.close()
    finally:
        pagina.close()
