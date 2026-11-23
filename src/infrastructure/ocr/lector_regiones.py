"""src/infrastructure/ocr/lector_regiones.py — OCR individual de las regiones que ubicó `localizador_regiones`.

El localizador (`localizar_region`) dice DÓNDE se espera el valor de un campo, como una `Caja` en píxeles de la
página. Este módulo recorta esa caja, la prepara y la pasa por Tesseract sola, para poder comparar su lectura con
la del OCR de página completa. Es EXPERIMENTAL: no forma parte del flujo de producción y no hay garantía de que
leer por regiones sea mejor que leer la página entera (ver `scripts/experimentar_roi_ocr.py`).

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

import math
from dataclasses import dataclass
from statistics import fmean

from PIL import Image, ImageOps

from src.infrastructure.ocr.extractor_texto_ocr import TIMEOUT_PAGINA_S, reconocer_palabras, validar_timeout
from src.infrastructure.ocr.localizador_regiones import Caja, RegionCampo
from src.infrastructure.ocr.palabras_ocr import PalabraOcr
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina
from src.infrastructure.ocr.verificador_tesseract import IDIOMA_POR_DEFECTO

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


@dataclass(frozen=True)
class LecturaRegion:
    """Lo que leyó el OCR en un recorte.

    `caja` es el recorte efectivo (ya acotado a la imagen). `texto` son las palabras en orden de lectura separadas
    por un espacio (vacío si no se leyó nada). `confianza` es la media de las palabras (0 a 100) o `None` si no hubo
    palabras. `palabras` conserva cada una con sus coordenadas RELATIVAS al recorte original (sin ampliar ni borde),
    acotadas a ese recorte: una palabra que Tesseract ubicó sobre el borde agregado queda recortada contra su límite.
    """

    campo: str
    caja: Caja
    texto: str
    confianza: float | None
    palabras: tuple[PalabraOcr, ...] = ()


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


def _exigir_tamano_razonable(efectiva: Caja, configuracion: ConfiguracionLectura) -> None:
    """Rechaza, ANTES de recortar o procesar nada, un recorte cuya imagen final (ampliada y con borde) es excesiva."""
    margen = 2 * configuracion.borde_px
    ancho = efectiva.ancho * configuracion.escala + margen
    alto = efectiva.alto * configuracion.escala + margen
    if max(ancho, alto) > LADO_MAXIMO_PX:
        raise ValueError(
            f"La imagen final del recorte mediría {ancho}x{alto} px: el lado máximo es {LADO_MAXIMO_PX} px."
        )
    if ancho * alto > AREA_MAXIMA_PX:
        raise ValueError(
            f"La imagen final del recorte mediría {ancho}x{alto} px ({ancho * alto} px en total): "
            f"el área máxima es {AREA_MAXIMA_PX} px."
        )


def _preparar(recorte: Image.Image, configuracion: ConfiguracionLectura) -> Image.Image:
    """Preprocesa, amplía y agrega el borde blanco. Devuelve la imagen que se le entrega a Tesseract."""
    imagen = preprocesar_pagina(recorte)
    if configuracion.escala > 1:
        tamano = (imagen.width * configuracion.escala, imagen.height * configuracion.escala)
        imagen = imagen.resize(tamano, Image.Resampling.LANCZOS)
    if configuracion.borde_px:
        imagen = ImageOps.expand(imagen, border=configuracion.borde_px, fill=_BLANCO)
    return imagen


def _a_coordenadas_del_recorte(palabra: PalabraOcr, efectiva: Caja, configuracion: ConfiguracionLectura) -> PalabraOcr:
    """Pasa la caja de una palabra de la imagen ampliada con borde a la del recorte original.

    La caja se redondea hacia afuera (izquierda y arriba hacia abajo; derecha y abajo hacia arriba) para que una
    palabra diminuta no se reduzca a una caja sin área, y se acota al recorte: una palabra sobre el borde agregado
    no queda con coordenadas negativas ni fuera del recorte. Si queda entera sobre el borde, su caja es vacía.
    """
    escala, borde = configuracion.escala, configuracion.borde_px
    izquierda = min(max(math.floor((palabra.izquierda - borde) / escala), 0), efectiva.ancho)
    arriba = min(max(math.floor((palabra.arriba - borde) / escala), 0), efectiva.alto)
    derecha = min(max(math.ceil((palabra.derecha - borde) / escala), 0), efectiva.ancho)
    abajo = min(max(math.ceil((palabra.abajo - borde) / escala), 0), efectiva.alto)
    return PalabraOcr(
        texto=palabra.texto,
        izquierda=izquierda,
        arriba=arriba,
        ancho=derecha - izquierda,
        alto=abajo - arriba,
        confianza=palabra.confianza,
        bloque=palabra.bloque,
        parrafo=palabra.parrafo,
        linea=palabra.linea,
    )


def leer_region(
    imagen: Image.Image,
    region: RegionCampo | Caja,
    *,
    configuracion: ConfiguracionLectura | None = None,
    idioma: str = IDIOMA_POR_DEFECTO,
    timeout_s: float = TIMEOUT_PAGINA_S,
    verificar: bool = True,
) -> LecturaRegion:
    """Lee con OCR el recorte de `region` (una `RegionCampo` del localizador o una `Caja` suelta) de la `imagen`.

    La caja debe estar en píxeles de esta misma `imagen`. Sin `configuracion` se usan los valores por defecto de
    `ConfiguracionLectura`. Un recorte sin texto no es un error: devuelve `texto=""` y `confianza=None`; pero
    ojo, con el modo de una línea Tesseract puede inventar un carácter suelto de baja confianza sobre una zona
    en blanco. `timeout_s` rige cada llamada a Tesseract. `verificar=False` omite la verificación previa de
    Tesseract (ver `reconocer_palabras`): para quien lee varias regiones y ya verificó una vez.

    Lanza `ValueError` si el tiempo máximo, la caja o la imagen son inválidos, o si la imagen final del recorte
    superaría `LADO_MAXIMO_PX` o `AREA_MAXIMA_PX`; todo eso se comprueba antes de recortar o procesar. Propaga
    `OcrNoDisponibleError` y `OcrTiempoExcedidoError` de Tesseract. No modifica la `imagen` ni registra el texto.
    """
    validar_timeout(timeout_s)
    configuracion = configuracion or ConfiguracionLectura()
    campo, caja = (region.campo, region.region) if isinstance(region, RegionCampo) else ("", region)
    efectiva = _acotar(imagen.size, caja)
    _exigir_tamano_razonable(efectiva, configuracion)
    palabras = reconocer_palabras(
        _preparar(_recortar(imagen, efectiva), configuracion),
        idioma=idioma,
        timeout_s=timeout_s,
        configuracion=configuracion.opciones_tesseract,
        verificar=verificar,
    )
    relativas = tuple(_a_coordenadas_del_recorte(p, efectiva, configuracion) for p in palabras)
    return LecturaRegion(
        campo=campo,
        caja=efectiva,
        texto=" ".join(p.texto for p in relativas),
        confianza=fmean(p.confianza for p in relativas) if relativas else None,
        palabras=relativas,
    )
