"""tests/integration/ocr/test_preprocesado_comparativo.py — el preprocesamiento opcional frente al actual, con Tesseract REAL.

Compara, sobre una factura SINTÉTICA, la lectura con el preprocesamiento actual y con las opciones experimentales
(corrección de inclinación y binarización adaptativa). Los umbrales de este módulo no son suposiciones: se fijaron
a partir de mediciones locales con Tesseract 5.3.4 en Ubuntu (un experimento que no forma parte del repositorio),
dejando un margen amplio. Aun así dependen de la página sintética y de la versión del motor, y no demuestran nada sobre
facturas reales.

Si `tesseract` no está en el PATH, el módulo se OMITE.
"""

import difflib
import re
import shutil

import pytesseract
import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

from src.infrastructure.ocr.correccion_inclinacion import calcular_angulo_correccion
from src.infrastructure.ocr.extractor_texto_ocr import _reconstruir_lineas
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina

pytestmark = pytest.mark.skipif(
    shutil.which("tesseract") is None,
    reason="Tesseract no está instalado (no figura en el PATH): no se puede comparar con el motor real.",
)

LINEAS = (
    "FACTURA DE ENERGIA ELECTRICA",
    "Cliente numero 12345678 Periodo octubre 2026",
    "Potencia contratada 150 kW Potencia registrada 132 kW",
    "Total a pagar 1500 pesos vencimiento 15 de noviembre",
)
RENGLONES = 14
ANCHO, ALTO = 1700, 2200
TOLERANCIA_GRADOS = 0.3


def _pagina_limpia() -> Image.Image:
    pagina = Image.new("L", (ANCHO, ALTO), 255)
    lapiz = ImageDraw.Draw(pagina)
    fuente = ImageFont.load_default(size=40)
    for numero in range(RENGLONES):
        lapiz.text((100, 100 + 140 * numero), LINEAS[numero % len(LINEAS)], fill=0, font=fuente)
    return pagina


def _inclinada(grados: float) -> Image.Image:
    return _pagina_limpia().rotate(grados, resample=Image.Resampling.BICUBIC, fillcolor=255)


def _con_sombra(pagina: Image.Image) -> Image.Image:
    degradado = Image.linear_gradient("L").rotate(90).resize(pagina.size).point(lambda v: int(90 + v * 165 / 255))
    return ImageChops.multiply(pagina, degradado)


def _palabras(texto: str) -> list[str]:
    return re.findall(r"\w+", texto.lower())


def _leer(imagen: Image.Image) -> str:
    datos = pytesseract.image_to_data(imagen, lang="spa", output_type=pytesseract.Output.DICT, timeout=120)
    return "\n".join(_reconstruir_lineas(datos))


def _recall(texto: str) -> float:
    esperadas = _palabras("\n".join(LINEAS[n % len(LINEAS)] for n in range(RENGLONES)))
    return sum(palabra in set(_palabras(texto)) for palabra in esperadas) / len(esperadas)


def _similitud(texto: str) -> float:
    referencia = " ".join(_palabras("\n".join(LINEAS[n % len(LINEAS)] for n in range(RENGLONES))))
    return difflib.SequenceMatcher(None, referencia, " ".join(_palabras(texto))).ratio()


# --- Corrección de inclinación ----------------------------------------------------------------------------------


@pytest.mark.parametrize("inclinacion", [2.0, -3.0, 5.0, -5.0])
def test_el_signo_del_angulo_es_correcto_con_texto_real(inclinacion):
    assert calcular_angulo_correccion(_inclinada(inclinacion)) == pytest.approx(-inclinacion, abs=TOLERANCIA_GRADOS)


def test_una_pagina_derecha_queda_igual_con_la_correccion_de_inclinacion():
    pagina = _pagina_limpia()

    assert preprocesar_pagina(pagina, corregir_inclinacion=True).tobytes() == preprocesar_pagina(pagina).tobytes()


@pytest.mark.parametrize("inclinacion", [2.0, -3.0])
def test_con_poca_inclinacion_la_correccion_no_empeora_la_lectura(inclinacion):
    pagina = _inclinada(inclinacion)

    actual = _similitud(_leer(preprocesar_pagina(pagina)))
    corregida = _similitud(_leer(preprocesar_pagina(pagina, corregir_inclinacion=True)))

    assert actual >= 0.9  # con esta inclinación Tesseract ya lee bien la página sin corregirla
    assert corregida >= actual - 0.02


def test_con_5_grados_la_correccion_mejora_la_lectura():
    pagina = _inclinada(5.0)

    actual = _similitud(_leer(preprocesar_pagina(pagina)))
    corregida = _similitud(_leer(preprocesar_pagina(pagina, corregir_inclinacion=True)))

    assert corregida >= 0.9
    assert corregida > actual + 0.1  # medido: 0,72 sin corregir y 1,00 corrigiendo


def test_una_inclinacion_fuera_del_rango_no_se_corrige_con_texto_real():
    pagina = _inclinada(10.0)

    assert calcular_angulo_correccion(pagina) == 0.0
    assert preprocesar_pagina(pagina, corregir_inclinacion=True).tobytes() == preprocesar_pagina(pagina).tobytes()


# --- Binarización adaptativa ------------------------------------------------------------------------------------


def test_con_una_sombra_la_binarizacion_adaptativa_lee_lo_que_el_preprocesamiento_actual_no():
    pagina = _con_sombra(_pagina_limpia())

    actual = _recall(_leer(preprocesar_pagina(pagina)))
    con_otsu = _recall(_leer(preprocesar_pagina(pagina, aplicar_otsu=True)))
    adaptativa = _recall(_leer(preprocesar_pagina(pagina, binarizacion_adaptativa=True)))

    assert adaptativa >= 0.9
    assert adaptativa > actual + 0.3  # medido: 0,29 con el preprocesamiento actual y 1,00 con la adaptativa
    assert adaptativa > con_otsu + 0.3  # Otsu, con un único umbral, tampoco resuelve la sombra (medido: 0,29)


def test_en_una_pagina_limpia_la_binarizacion_adaptativa_no_empeora_la_lectura():
    pagina = _pagina_limpia()

    actual = _similitud(_leer(preprocesar_pagina(pagina)))
    adaptativa = _similitud(_leer(preprocesar_pagina(pagina, binarizacion_adaptativa=True)))

    assert actual >= 0.95
    assert adaptativa >= actual - 0.02
