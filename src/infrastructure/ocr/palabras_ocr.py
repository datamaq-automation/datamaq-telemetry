"""src/infrastructure/ocr/palabras_ocr.py — las palabras que reconoce Tesseract, con su posición en la página.

`pytesseract.image_to_data` devuelve, además del texto, la caja de cada palabra (`left`, `top`, `width`, `height`),
su confianza y a qué bloque, párrafo y línea pertenece. `extractor_texto_ocr` solo usa el texto para armar las
líneas; este módulo conserva esa geometría para poder ubicar regiones de la página (ver `localizador_regiones`).

Es puro: no ejecuta Tesseract ni toca imágenes. Solo transforma el diccionario que ya devolvió `image_to_data`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PalabraOcr:
    """Una palabra reconocida y su caja en píxeles (el origen es la esquina superior izquierda de la imagen).

    `bloque`, `parrafo` y `linea` son los índices de agrupación de Tesseract: las palabras de una misma línea
    comparten los tres (`linea` por sí solo se reinicia en cada párrafo). `confianza` va de 0 a 100.
    """

    texto: str
    izquierda: int
    arriba: int
    ancho: int
    alto: int
    confianza: float
    bloque: int = 0
    parrafo: int = 0
    linea: int = 0

    @property
    def derecha(self) -> int:
        return self.izquierda + self.ancho

    @property
    def abajo(self) -> int:
        return self.arriba + self.alto

    @property
    def clave_de_linea(self) -> tuple[int, int, int]:
        return (self.bloque, self.parrafo, self.linea)

    @property
    def tiene_caja_valida(self) -> bool:
        """Una caja es válida si tiene ancho y alto positivos y su esquina no queda en coordenadas negativas."""
        return self.ancho > 0 and self.alto > 0 and self.izquierda >= 0 and self.arriba >= 0


def palabras_desde_datos(datos: Mapping[str, Sequence[Any]]) -> list[PalabraOcr]:
    """Convierte el diccionario de `pytesseract.image_to_data` en la lista de palabras, en orden de lectura.

    Se conservan las mismas filas que cuentan para la confianza media del extractor (`_confianzas_de_palabras`):
    las que tienen texto y una confianza no negativa. Las filas estructurales (página, bloque, párrafo y línea,
    sin texto y con confianza -1) no son palabras y se omiten. Las cajas se devuelven tal como las entregó
    Tesseract, incluso si fueran inválidas: decidir qué hacer con ellas le corresponde a quien las usa.

    Lanza `KeyError` si falta alguna columna y `ValueError` si las columnas tienen largos distintos: son datos
    mal formados y es mejor fallar que devolver una lista incompleta sin avisar.
    """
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
    palabras: list[PalabraOcr] = []
    for texto, izquierda, arriba, ancho, alto, confianza, bloque, parrafo, linea in columnas:
        # Se escribe como `not >= 0` (y no `< 0`) para que un NaN se descarte, igual que en `_confianzas_de_palabras`.
        if not texto.strip() or not float(confianza) >= 0:
            continue
        palabras.append(
            PalabraOcr(
                texto=texto.strip(),
                izquierda=int(izquierda),
                arriba=int(arriba),
                ancho=int(ancho),
                alto=int(alto),
                confianza=float(confianza),
                bloque=int(bloque),
                parrafo=int(parrafo),
                linea=int(linea),
            )
        )
    return palabras
