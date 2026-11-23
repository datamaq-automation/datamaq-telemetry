"""src/infrastructure/ocr/lector_regiones.py — OCR individual de las regiones que ubicó `localizador_regiones`.

El localizador (`localizar_region`) dice DÓNDE se espera el valor de un campo, como una `Caja` en píxeles de la
página. Este módulo recorta esa caja, la prepara y la pasa por Tesseract sola, para poder comparar su lectura con
la del OCR de página completa. Es EXPERIMENTAL: no forma parte del flujo de producción y no hay garantía de que
leer por regiones sea mejor que leer la página entera: no se comparó con facturas reales.

Pasos de `leer_region`: validar el tiempo máximo → acotar la caja a la imagen → comprobar que la imagen que se
le va a dar a Tesseract no sea desmesurada → recortar → preprocesar con `preprocesar_pagina` → ampliar con
Lanczos → agregar un borde blanco → `reconocer_palabras` con las opciones de segmentación → unir el texto y
promediar la confianza. Las cajas deben haberse medido sobre la MISMA imagen que se recorta: no se hace ninguna
conversión entre imágenes de distinta resolución o preprocesado.

Límites de tamaño (protegen la memoria): la imagen FINAL (recorte ya ampliado y con borde) no puede superar
`LADO_MAXIMO_PX` por lado ni `AREA_MAXIMA_PX` en total. Una región razonable queda muy por debajo: un campo de
300x60 px, ampliado 3 veces y con borde de 20 px, mide unos 0,2 megapíxeles.

No registra el texto leído, que puede tener datos privados.
"""

from dataclasses import dataclass

from PIL import Image

from src.infrastructure.ocr.localizador_regiones import Caja

# Valores iniciales PROVISIONALES, pendientes de calibrar con facturas reales.
ESCALA_POR_DEFECTO = 3
MODO_UNA_LINEA = 7  # `--psm 7`: trata el recorte como una sola línea de texto
MODO_BLOQUE = 6  # `--psm 6`: trata el recorte como un bloque uniforme de texto
BORDE_POR_DEFECTO_PX = 20

ESCALA_MAXIMA = 8
MODO_MINIMO, MODO_MAXIMO = 3, 13  # modos de segmentación de página de Tesseract que reconocen texto
BORDE_MAXIMO_PX = 200
LADO_MAXIMO_PX = 10_000  # tope del lado de la imagen final (recorte ampliado y con borde)
AREA_MAXIMA_PX = 10_000_000  # tope del área de la imagen final: 10 MB en escala de grises, antes de las copias
_BLANCO = 255
_CARACTERES_NO_PERMITIDOS_EN_LISTA = frozenset("\"'\\")  # la lista viaja dentro de una línea de comandos


@dataclass(frozen=True)
class ConfiguracionLectura:
    """Cómo se lee cada recorte.

    `escala`: veces que se amplía el recorte antes del OCR (entero de 1 a 8). `modo_segmentacion`: el `--psm` de
    Tesseract (de 3 a 13; 7 = una línea, 6 = bloque). `caracteres_permitidos`: lista blanca de caracteres que
    Tesseract puede devolver, o `None` (por defecto) para no restringir nada. La lista blanca puede ocultar
    errores (una "O" se convierte en "0" sin avisar y la confianza no lo refleja), por eso está apagada; solo
    admite caracteres imprimibles, sin espacios, comillas ni barras invertidas (viaja en una línea de comandos).
    `borde_px`: margen blanco que se agrega alrededor del recorte ampliado (de 0 a 200).

    Lanza `ValueError` si algún valor es inválido.
    """

    escala: int = ESCALA_POR_DEFECTO
    modo_segmentacion: int = MODO_UNA_LINEA
    caracteres_permitidos: str | None = None
    borde_px: int = BORDE_POR_DEFECTO_PX

    def __post_init__(self) -> None:
        _exigir_entero("escala", self.escala, 1, ESCALA_MAXIMA)
        _exigir_entero("modo_segmentacion", self.modo_segmentacion, MODO_MINIMO, MODO_MAXIMO)
        _exigir_entero("borde_px", self.borde_px, 0, BORDE_MAXIMO_PX)
        lista = self.caracteres_permitidos
        if lista is None:
            return
        if not isinstance(lista, str) or not lista:
            raise ValueError("caracteres_permitidos debe ser None o un texto no vacío.")
        if any(not c.isprintable() or c.isspace() or c in _CARACTERES_NO_PERMITIDOS_EN_LISTA for c in lista):
            raise ValueError(
                "caracteres_permitidos solo admite caracteres imprimibles, sin espacios, comillas ni barras invertidas."
            )

    @property
    def opciones_tesseract(self) -> str:
        """Las opciones de línea de comandos de Tesseract que corresponden a esta configuración."""
        opciones = f"--psm {self.modo_segmentacion}"
        if self.caracteres_permitidos is not None:
            opciones += f" -c tessedit_char_whitelist={self.caracteres_permitidos}"
        return opciones


def _exigir_entero(nombre: str, valor: int, minimo: int, maximo: int) -> None:
    if isinstance(valor, bool) or not isinstance(valor, int) or not minimo <= valor <= maximo:
        raise ValueError(f"{nombre} debe ser un entero entre {minimo} y {maximo}, se recibió {valor!r}.")


def _acotar(tamano: tuple[int, int], caja: Caja) -> Caja:
    """Valida `caja` y la acota a una imagen de `tamano` (ancho, alto). No toca ningún píxel."""
    ancho, alto = tamano
    if ancho <= 0 or alto <= 0:
        raise ValueError(f"La imagen debe tener ancho y alto positivos, se recibió {tamano}.")
    if caja.ancho <= 0 or caja.alto <= 0:
        raise ValueError(f"La caja debe tener ancho y alto positivos, se recibió {caja}.")
    efectiva = Caja(max(caja.izquierda, 0), max(caja.arriba, 0), min(caja.derecha, ancho), min(caja.abajo, alto))
    if efectiva.ancho <= 0 or efectiva.alto <= 0:
        raise ValueError(f"La caja {caja} queda fuera de la imagen de {ancho}x{alto}.")
    return efectiva


def _recortar(imagen: Image.Image, efectiva: Caja) -> Image.Image:
    return imagen.crop((efectiva.izquierda, efectiva.arriba, efectiva.derecha, efectiva.abajo))


def recortar_region(imagen: Image.Image, caja: Caja) -> tuple[Image.Image, Caja]:
    """Recorta `caja` de la `imagen` y devuelve (copia del recorte, caja efectiva ya acotada a la imagen).

    La imagen original no se modifica. Lanza `ValueError` si la imagen no tiene dimensiones positivas, si la caja
    está invertida o vacía, o si queda totalmente fuera de la imagen (un recorte parcial sí se acepta y se acota).
    """
    efectiva = _acotar(imagen.size, caja)
    return _recortar(imagen, efectiva), efectiva
