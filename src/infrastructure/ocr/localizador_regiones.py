"""src/infrastructure/ocr/localizador_regiones.py — ubica en una página la región donde está el valor de un campo.

Una factura rotula sus datos ("Total a pagar", "Fecha de emisión"...) y el valor suele estar a la derecha de la
etiqueta o justo debajo. Este módulo busca la etiqueta entre las palabras que reconoció Tesseract (con su caja) y
calcula la región vecina donde debería estar el valor. NO lee esa región: devuelve solo su rectángulo.

No usa coordenadas absolutas: la región se mide en múltiplos de la altura de la etiqueta, así que se adapta a la
resolución de la imagen y al lugar donde esté la etiqueta. Cada campo se describe con una `ConfiguracionCampo`
explícita; no hay configuraciones por defecto porque las etiquetas dependen de cada distribuidora y todavía no se
validaron contra facturas reales.

Es puro y determinista: recibe palabras y el tamaño de la imagen, y no ejecuta Tesseract ni abre imágenes.
Convenciones: coordenadas en píxeles con el origen arriba a la izquierda; una `Caja` incluye `izquierda` y `arriba`
y excluye `derecha` y `abajo`.
"""

import math
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from src.infrastructure.ocr.palabras_ocr import PalabraOcr


class Direccion(Enum):
    """Hacia dónde está el valor respecto de su etiqueta."""

    DERECHA = "derecha"
    DEBAJO = "debajo"


class Ocurrencia(Enum):
    """Qué hacer si la etiqueta aparece más de una vez en la página (por ejemplo, "TOTAL" en varias secciones)."""

    UNICA = "unica"  # no elegir: si hay más de una, el resultado es ambiguo
    PRIMERA = "primera"  # la primera en el orden de lectura
    ULTIMA = "ultima"  # la última en el orden de lectura


class EstadoLocalizacion(Enum):
    ENCONTRADA = "encontrada"  # hay una única región
    NO_ENCONTRADA = "no_encontrada"  # ninguna etiqueta coincide
    AMBIGUA = "ambigua"  # varias etiquetas coinciden y la configuración pide `Ocurrencia.UNICA`
    FUERA_DE_LA_IMAGEN = "fuera_de_la_imagen"  # hay etiqueta, pero su región queda totalmente fuera de la imagen


@dataclass(frozen=True)
class Caja:
    izquierda: int
    arriba: int
    derecha: int
    abajo: int

    @property
    def ancho(self) -> int:
        return self.derecha - self.izquierda

    @property
    def alto(self) -> int:
        return self.abajo - self.arriba


@dataclass(frozen=True)
class ConfiguracionCampo:
    """Cómo encontrar un campo: qué etiquetas lo rotulan y qué región vecina examinar.

    - `etiquetas`: frases alternativas que rotulan el campo (por ejemplo, ("total a pagar", "importe total")). Se
      puede pasar una tupla o una lista, pero siempre se guarda como tupla. Cada frase es una secuencia de palabras
      consecutivas de la misma línea. La comparación ignora mayúsculas, tildes y signos de puntuación. El OCR puede
      leer distinto una misma etiqueta: conviene listar las variantes.
    - `direccion`: si el valor está a la derecha de la etiqueta o debajo.
    - `largo_en_alturas`: cuánto se extiende la región en esa dirección, en múltiplos de la altura de la etiqueta.
    - `separacion_en_alturas`: hueco entre la etiqueta y la región, en múltiplos de la altura de la etiqueta.
    - `margen_en_alturas`: cuánto se agranda la región en el sentido perpendicular, a cada lado de la etiqueta
      (la misma unidad). A la derecha agranda hacia arriba y abajo; debajo, hacia la izquierda y la derecha.
    - `ocurrencia`: qué hacer si la etiqueta aparece varias veces.
    - `confianza_minima_etiqueta`: las palabras con menos confianza (0 a 100) no se consideran etiqueta.
    """

    nombre: str
    etiquetas: tuple[str, ...]
    direccion: Direccion
    largo_en_alturas: float
    separacion_en_alturas: float = 0.5
    margen_en_alturas: float = 0.3
    ocurrencia: Ocurrencia = Ocurrencia.UNICA
    confianza_minima_etiqueta: float = 0.0

    def __post_init__(self) -> None:
        self._validar_tipos()
        # Se guarda siempre como tupla (aunque se reciba una lista): así la configuración no se puede alterar después
        # de validada ni deja de ser hashable. `object.__setattr__` es la forma de asignar en una clase `frozen`.
        object.__setattr__(self, "etiquetas", tuple(self.etiquetas))
        if not self.nombre.strip():
            raise ValueError("nombre no puede estar vacío.")
        if not self.etiquetas:
            raise ValueError(f"El campo '{self.nombre}' necesita al menos una etiqueta.")
        if any(not frase for frase in self.frases_normalizadas()):
            raise ValueError(f"El campo '{self.nombre}' tiene una etiqueta vacía o sin letras ni dígitos.")
        if not (_es_finito(self.largo_en_alturas) and self.largo_en_alturas > 0):
            raise ValueError(
                f"largo_en_alturas debe ser un número finito mayor que 0, se recibió {self.largo_en_alturas}."
            )
        for nombre_param, valor in (
            ("separacion_en_alturas", self.separacion_en_alturas),
            ("margen_en_alturas", self.margen_en_alturas),
        ):
            if not (_es_finito(valor) and valor >= 0):
                raise ValueError(f"{nombre_param} debe ser un número finito no negativo, se recibió {valor}.")
        if not 0 <= self.confianza_minima_etiqueta <= 100:
            raise ValueError(
                f"confianza_minima_etiqueta debe estar entre 0 y 100, se recibió {self.confianza_minima_etiqueta}."
            )

    def _validar_tipos(self) -> None:
        """Rechaza los tipos equivocados, que de otro modo darían un comportamiento silenciosamente distinto.

        Por ejemplo, `etiquetas="total"` (sin la coma de la tupla) se leería como cinco etiquetas de una letra, y un
        `direccion` que no fuera el enum caería en la rama de "debajo".
        """
        if not isinstance(self.nombre, str):
            raise ValueError(f"nombre debe ser un texto, se recibió {type(self.nombre).__name__}.")
        if isinstance(self.etiquetas, str) or not isinstance(self.etiquetas, (tuple, list)):
            raise ValueError(
                "etiquetas debe ser una tupla o lista de textos (por ejemplo, ('total a pagar',)), "
                f"se recibió {type(self.etiquetas).__name__}."
            )
        if not all(isinstance(etiqueta, str) for etiqueta in self.etiquetas):
            raise ValueError(f"Todas las etiquetas del campo '{self.nombre}' deben ser textos.")
        if not isinstance(self.direccion, Direccion):
            raise ValueError(f"direccion debe ser un valor de Direccion, se recibió {self.direccion!r}.")
        if not isinstance(self.ocurrencia, Ocurrencia):
            raise ValueError(f"ocurrencia debe ser un valor de Ocurrencia, se recibió {self.ocurrencia!r}.")
        for nombre_param, valor in (
            ("largo_en_alturas", self.largo_en_alturas),
            ("separacion_en_alturas", self.separacion_en_alturas),
            ("margen_en_alturas", self.margen_en_alturas),
            ("confianza_minima_etiqueta", self.confianza_minima_etiqueta),
        ):
            if isinstance(valor, bool) or not isinstance(valor, (int, float)):
                raise ValueError(f"{nombre_param} debe ser un número, se recibió {valor!r}.")

    def frases_normalizadas(self) -> tuple[tuple[str, ...], ...]:
        """Cada etiqueta como la secuencia de sus palabras ya normalizadas (minúsculas, sin tildes ni signos)."""
        return tuple(tuple(_normalizar_frase(etiqueta)) for etiqueta in self.etiquetas)


@dataclass(frozen=True)
class RegionCampo:
    """Una etiqueta encontrada y la región donde se espera su valor (ya recortada a los límites de la imagen)."""

    campo: str
    etiqueta: Caja
    region: Caja


@dataclass(frozen=True)
class ResultadoLocalizacion:
    """Resultado de buscar un campo. `regiones` tiene una sola región si `estado` es `ENCONTRADA`, todas las
    candidatas (en orden de lectura) si es `AMBIGUA`, y está vacío en los demás casos."""

    campo: str
    estado: EstadoLocalizacion
    regiones: tuple[RegionCampo, ...] = ()

    @property
    def region(self) -> RegionCampo | None:
        """La región elegida, o `None` si no hay una única región (no se encontró, es ambigua o quedó fuera)."""
        return self.regiones[0] if self.estado is EstadoLocalizacion.ENCONTRADA else None


def localizar_region(
    palabras: Sequence[PalabraOcr], campo: ConfiguracionCampo, tamano_imagen: tuple[int, int]
) -> ResultadoLocalizacion:
    """Busca la etiqueta de `campo` entre las `palabras` y calcula la región vecina donde se espera su valor.

    `tamano_imagen` es (ancho, alto) en píxeles de la imagen sobre la que Tesseract midió las cajas. Se ignoran las
    palabras con caja inválida (ancho o alto no positivos, coordenadas negativas o totalmente fuera de la imagen),
    las que no tienen letras ni dígitos y las que no alcanzan `confianza_minima_etiqueta`. Una etiqueta que sobresale
    de la imagen se recorta a sus límites.

    Lanza `ValueError` si el tamaño de la imagen no es positivo (error de uso).
    """
    ancho, alto = tamano_imagen
    if ancho <= 0 or alto <= 0:
        raise ValueError(f"tamano_imagen debe tener ancho y alto positivos, se recibió {tamano_imagen}.")

    etiquetas = _buscar_etiquetas(palabras, campo, tamano_imagen)
    candidatas = [
        RegionCampo(campo.nombre, caja_etiqueta, region)
        for caja_etiqueta in etiquetas
        if (region := _calcular_region(caja_etiqueta, campo, tamano_imagen)) is not None
    ]
    if not candidatas:
        estado = EstadoLocalizacion.FUERA_DE_LA_IMAGEN if etiquetas else EstadoLocalizacion.NO_ENCONTRADA
        return ResultadoLocalizacion(campo.nombre, estado)
    if len(candidatas) == 1 or campo.ocurrencia is Ocurrencia.PRIMERA:
        return ResultadoLocalizacion(campo.nombre, EstadoLocalizacion.ENCONTRADA, (candidatas[0],))
    if campo.ocurrencia is Ocurrencia.ULTIMA:
        return ResultadoLocalizacion(campo.nombre, EstadoLocalizacion.ENCONTRADA, (candidatas[-1],))
    return ResultadoLocalizacion(campo.nombre, EstadoLocalizacion.AMBIGUA, tuple(candidatas))


def localizar_regiones(
    palabras: Sequence[PalabraOcr], campos: Sequence[ConfiguracionCampo], tamano_imagen: tuple[int, int]
) -> dict[str, ResultadoLocalizacion]:
    """Localiza varios campos a la vez. La clave del resultado es el nombre de cada campo.

    Lanza `ValueError` si dos campos tienen el mismo nombre (el resultado de uno taparía al otro).
    """
    nombres = [campo.nombre for campo in campos]
    if len(set(nombres)) != len(nombres):
        raise ValueError(f"Los nombres de los campos no pueden repetirse: {nombres}.")
    return {campo.nombre: localizar_region(palabras, campo, tamano_imagen) for campo in campos}


def _es_finito(valor: float) -> bool:
    """Como `math.isfinite`, pero un entero demasiado grande para un `float` también cuenta como no finito."""
    try:
        return math.isfinite(valor)
    except OverflowError:
        return False


def _acotar(valor: float, maximo: int) -> float:
    """Limita `valor` al rango [0, maximo]. Funciona también con infinitos, que quedan en un extremo."""
    return min(max(valor, 0.0), float(maximo))


def _normalizar_palabra(texto: str) -> str:
    """Minúsculas, sin tildes y sin signos: "Emisión:" y "emision" quedan iguales; "---" queda vacío."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", texto.casefold()) if not unicodedata.combining(c))
    return "".join(c for c in sin_tildes if c.isalnum())


def _normalizar_frase(frase: str) -> list[str]:
    return [palabra for palabra in (_normalizar_palabra(p) for p in frase.split()) if palabra]


def _caja_visible(palabra: PalabraOcr, tamano_imagen: tuple[int, int]) -> Caja | None:
    """La caja de la palabra recortada a la imagen, o `None` si es inválida o queda totalmente fuera."""
    if not palabra.tiene_caja_valida:
        return None
    ancho, alto = tamano_imagen
    caja = Caja(palabra.izquierda, palabra.arriba, min(palabra.derecha, ancho), min(palabra.abajo, alto))
    return caja if caja.ancho > 0 and caja.alto > 0 else None


def _buscar_etiquetas(
    palabras: Sequence[PalabraOcr], campo: ConfiguracionCampo, tamano_imagen: tuple[int, int]
) -> list[Caja]:
    """Cajas de todas las etiquetas del campo, en orden de lectura. Si dos variantes se superponen, gana la más larga.

    Una palabra con caja inválida o con confianza insuficiente NO se saca de la secuencia: ocupa su lugar y hace que
    ninguna etiqueta que la incluya coincida. Si se la sacara, "Total", una palabra descartada y "a pagar" se
    leerían como la etiqueta "total a pagar" aunque entre ellas haya otra palabra. Solo se pasan por alto las
    palabras formadas únicamente por signos (como un guion suelto), que no cuentan como palabras de la etiqueta.
    """
    # Una posición por palabra con letras o dígitos: (palabra normalizada, palabra, caja visible o None si es inutilizable).
    posiciones: list[tuple[str, PalabraOcr, Caja | None]] = []
    for palabra in palabras:
        normalizada = _normalizar_palabra(palabra.texto)
        if not normalizada:
            continue
        caja = _caja_visible(palabra, tamano_imagen)
        utilizable = caja is not None and palabra.confianza >= campo.confianza_minima_etiqueta
        posiciones.append((normalizada, palabra, caja if utilizable else None))

    coincidencias: list[tuple[int, int]] = []  # (posición de la primera palabra, cantidad de palabras)
    for frase in campo.frases_normalizadas():
        for inicio in range(len(posiciones) - len(frase) + 1):
            ventana = posiciones[inicio : inicio + len(frase)]
            todas_utilizables = all(caja is not None for _, _, caja in ventana)
            misma_linea = len({palabra.clave_de_linea for _, palabra, _ in ventana}) == 1
            if todas_utilizables and misma_linea and tuple(normalizada for normalizada, _, _ in ventana) == frase:
                coincidencias.append((inicio, len(frase)))

    ocupadas: set[int] = set()
    elegidas: list[tuple[int, int]] = []
    for inicio, largo in sorted(set(coincidencias), key=lambda c: (-c[1], c[0])):
        lugares = set(range(inicio, inicio + largo))
        if not lugares & ocupadas:
            ocupadas |= lugares
            elegidas.append((inicio, largo))

    return [_unir([caja for _, _, caja in posiciones[i : i + n] if caja is not None]) for i, n in sorted(elegidas)]


def _unir(cajas: Sequence[Caja]) -> Caja:
    return Caja(
        min(c.izquierda for c in cajas),
        min(c.arriba for c in cajas),
        max(c.derecha for c in cajas),
        max(c.abajo for c in cajas),
    )


def _calcular_region(etiqueta: Caja, campo: ConfiguracionCampo, tamano_imagen: tuple[int, int]) -> Caja | None:
    """Región vecina a la etiqueta, recortada a la imagen; `None` si no queda ningún píxel dentro de ella."""
    altura = etiqueta.alto
    separacion = campo.separacion_en_alturas * altura
    largo = campo.largo_en_alturas * altura
    margen = campo.margen_en_alturas * altura
    if campo.direccion is Direccion.DERECHA:
        izquierda, derecha = etiqueta.derecha + separacion, etiqueta.derecha + separacion + largo
        arriba, abajo = etiqueta.arriba - margen, etiqueta.abajo + margen
    else:
        arriba, abajo = etiqueta.abajo + separacion, etiqueta.abajo + separacion + largo
        izquierda, derecha = etiqueta.izquierda - margen, etiqueta.derecha + margen

    # Primero se acota a la imagen y recién después se redondea a enteros: con parámetros finitos pero enormes los
    # cálculos de arriba pueden dar infinito, y `math.floor`/`math.ceil` fallarían con `OverflowError`.
    ancho_imagen, alto_imagen = tamano_imagen
    region = Caja(
        math.floor(_acotar(izquierda, ancho_imagen)),
        math.floor(_acotar(arriba, alto_imagen)),
        math.ceil(_acotar(derecha, ancho_imagen)),
        math.ceil(_acotar(abajo, alto_imagen)),
    )
    return region if region.ancho > 0 and region.alto > 0 else None
