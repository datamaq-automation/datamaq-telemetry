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
from dataclasses import dataclass
from enum import Enum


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


def _es_finito(valor: float) -> bool:
    """Como `math.isfinite`, pero un entero demasiado grande para un `float` también cuenta como no finito."""
    try:
        return math.isfinite(valor)
    except OverflowError:
        return False


def _normalizar_palabra(texto: str) -> str:
    """Minúsculas, sin tildes y sin signos: "Emisión:" y "emision" quedan iguales; "---" queda vacío."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", texto.casefold()) if not unicodedata.combining(c))
    return "".join(c for c in sin_tildes if c.isalnum())


def _normalizar_frase(frase: str) -> list[str]:
    return [palabra for palabra in (_normalizar_palabra(p) for p in frase.split()) if palabra]
