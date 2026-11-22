#!/usr/bin/env python3
"""experimentar_preprocesado_ocr.py — compara variantes del preprocesamiento de imágenes con el Tesseract real.

EXPERIMENTAL: no forma parte del flujo productivo ni de la suite de tests. Sirve para medir, con una factura
SINTÉTICA degradada de distintas maneras, si cada técnica (deskew, Otsu, binarización adaptativa) mejora o
empeora la lectura respecto del preprocesamiento actual. Los números dependen de la página sintética, de la
versión de Tesseract y de la máquina: no permiten generalizar a facturas reales.

Por cada degradación (inclinación, ruido, sombra, bajo contraste...) y cada variante se informa: recall de
palabras (fracción de las palabras esperadas que aparecen), similitud del texto (0 a 1), confianza media de
Tesseract y tiempos de preprocesado y de OCR. Además guarda, para cada degradación, un montaje con la imagen
original y las procesadas lado a lado.

Las imágenes se guardan en `--salida`, que DEBE estar fuera del repositorio. El script solo usa datos sintéticos;
si lo adaptara para facturas reales, esas imágenes contienen datos privados y no deben subirse al repositorio.

Uso (desde la raíz del repo):
    PYTHONPATH=. .venv/bin/python scripts/experimentar_preprocesado_ocr.py --salida ~/ws/experimentos-ocr
"""

import argparse
import difflib
import random
import re
import shutil
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytesseract
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

from src.infrastructure.ocr.extractor_texto_ocr import _confianzas_de_palabras, _reconstruir_lineas
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina

RAIZ_DEL_REPO = Path(__file__).resolve().parents[1]
LINEAS = (
    "FACTURA DE ENERGIA ELECTRICA",
    "Cliente numero 12345678 Periodo octubre 2026",
    "Potencia contratada 150 kW Potencia registrada 132 kW",
    "Total a pagar 1500 pesos vencimiento 15 de noviembre",
)
RENGLONES = 14
ANCHO, ALTO = 1700, 2200
MONTAJE_ANCHO_PX = 380

Variante = Callable[[Image.Image], Image.Image]
VARIANTES: dict[str, Variante] = {
    "original (solo grises)": ImageOps.grayscale,
    "actual": preprocesar_pagina,
    "+deskew": lambda i: preprocesar_pagina(i, corregir_inclinacion=True),
    "+otsu": lambda i: preprocesar_pagina(i, aplicar_otsu=True),
    "+adaptativa": lambda i: preprocesar_pagina(i, binarizacion_adaptativa=True),
    "+deskew+adaptativa": lambda i: preprocesar_pagina(i, corregir_inclinacion=True, binarizacion_adaptativa=True),
}


def _pagina_limpia() -> Image.Image:
    pagina = Image.new("L", (ANCHO, ALTO), 255)
    lapiz = ImageDraw.Draw(pagina)
    fuente = ImageFont.load_default(size=40)
    for numero in range(RENGLONES):
        lapiz.text((100, 100 + 140 * numero), LINEAS[numero % len(LINEAS)], fill=0, font=fuente)
    return pagina


def _inclinar(grados: float) -> Callable[[Image.Image], Image.Image]:
    return lambda i: i.rotate(grados, resample=Image.Resampling.BICUBIC, fillcolor=255)


def _sal_y_pimienta(pagina: Image.Image) -> Image.Image:
    azar = random.Random(2026)
    resultado = pagina.copy()
    for _ in range(ANCHO * ALTO // 100):  # 1 % de los píxeles
        resultado.putpixel((azar.randrange(ANCHO), azar.randrange(ALTO)), azar.choice((0, 255)))
    return resultado


def _con_sombra(pagina: Image.Image) -> Image.Image:
    degradado = Image.linear_gradient("L").rotate(90).resize(pagina.size).point(lambda v: int(90 + v * 165 / 255))
    return ImageChops.multiply(pagina, degradado)


def _bajo_contraste(pagina: Image.Image) -> Image.Image:
    return pagina.point(lambda v: 150 + v * 40 // 255)  # tinta 150 sobre papel 190


DEGRADACIONES: dict[str, Callable[[Image.Image], Image.Image]] = {
    "limpia": lambda i: i,
    "inclinada +2": _inclinar(2.0),
    "inclinada -3": _inclinar(-3.0),
    "inclinada +5": _inclinar(5.0),
    "inclinada +10 (fuera de rango)": _inclinar(10.0),
    "ruido sal y pimienta": _sal_y_pimienta,
    "sombra": _con_sombra,
    "bajo contraste": _bajo_contraste,
    "inclinada -2 + ruido + sombra": lambda i: _con_sombra(_sal_y_pimienta(_inclinar(-2.0)(i))),
}


def _palabras(texto: str) -> list[str]:
    return re.findall(r"\w+", texto.lower())


def _medir(imagen: Image.Image) -> tuple[float, float, float, float]:
    """(recall de palabras, similitud, confianza media, segundos de OCR) de una imagen ya preprocesada."""
    inicio = time.perf_counter()
    datos = pytesseract.image_to_data(imagen, lang="spa", output_type=pytesseract.Output.DICT, timeout=120)
    duracion = time.perf_counter() - inicio
    texto = "\n".join(_reconstruir_lineas(datos))
    esperadas = _palabras("\n".join(LINEAS[n % len(LINEAS)] for n in range(RENGLONES)))
    obtenidas = set(_palabras(texto))
    recall = sum(palabra in obtenidas for palabra in esperadas) / len(esperadas)
    referencia = " ".join(esperadas)
    similitud = difflib.SequenceMatcher(None, referencia, " ".join(_palabras(texto))).ratio()
    confianzas = _confianzas_de_palabras(datos)
    return recall, similitud, statistics.fmean(confianzas) if confianzas else 0.0, duracion


def _montaje(original: Image.Image, procesadas: dict[str, Image.Image]) -> Image.Image:
    miniaturas = {"original": ImageOps.grayscale(original), **procesadas}
    reducidas = {n: ImageOps.contain(i, (MONTAJE_ANCHO_PX, MONTAJE_ANCHO_PX * 3 // 2)) for n, i in miniaturas.items()}
    alto = max(i.height for i in reducidas.values()) + 20
    lienzo = Image.new("L", (MONTAJE_ANCHO_PX * len(reducidas), alto), 255)
    for posicion, (nombre, imagen) in enumerate(reducidas.items()):
        lienzo.paste(imagen, (posicion * MONTAJE_ANCHO_PX, 20))
        ImageDraw.Draw(lienzo).text((posicion * MONTAJE_ANCHO_PX + 4, 4), nombre, fill=0)
    return lienzo


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--salida", type=Path, required=True, help="carpeta (FUERA del repo) para los montajes")
    argumentos = parser.parse_args()

    salida = argumentos.salida.expanduser().resolve()
    if salida.is_relative_to(RAIZ_DEL_REPO):
        print(f"--salida no puede estar dentro del repositorio ({RAIZ_DEL_REPO}).", file=sys.stderr)
        return 2
    if shutil.which("tesseract") is None:
        print("Tesseract no está instalado: no se puede ejecutar el experimento.", file=sys.stderr)
        return 2
    salida.mkdir(parents=True, exist_ok=True)

    base = _pagina_limpia()
    print("| degradación | variante | recall | similitud | confianza | preproc. (ms) | OCR (s) |")
    print("|---|---|---|---|---|---|---|")
    for nombre_degradacion, degradar in DEGRADACIONES.items():
        degradada = degradar(base)
        procesadas: dict[str, Image.Image] = {}
        for nombre_variante, variante in VARIANTES.items():
            inicio = time.perf_counter()
            procesada = variante(degradada)
            preproceso_ms = (time.perf_counter() - inicio) * 1000
            recall, similitud, confianza, ocr_s = _medir(procesada)
            procesadas[nombre_variante] = procesada
            print(
                f"| {nombre_degradacion} | {nombre_variante} | {recall:.2f} | {similitud:.2f} | {confianza:.0f} "
                f"| {preproceso_ms:.0f} | {ocr_s:.1f} |"
            )
        nombre_archivo = re.sub(r"\W+", "_", nombre_degradacion) + ".png"
        _montaje(degradada, procesadas).save(salida / f"montaje_{nombre_archivo}")
    print(f"\nMontajes guardados en {salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
