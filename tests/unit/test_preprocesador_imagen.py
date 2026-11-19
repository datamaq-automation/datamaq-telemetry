"""tests/unit/test_preprocesador_imagen.py — Tests del preprocesamiento de páginas antes del OCR."""

import pytest
from PIL import Image, ImageDraw

from src.infrastructure.ocr.preprocesador_imagen import binarizar, calcular_umbral_otsu, preprocesar_pagina

FONDO = 200  # gris claro: el "papel"
TINTA = 40  # gris oscuro: el "texto"


def _pagina_con_bloque_oscuro() -> Image.Image:
    """Página sintética de 100x60: fondo gris claro y un bloque oscuro de 30x20 que simula texto."""
    imagen = Image.new("L", (100, 60), FONDO)
    ImageDraw.Draw(imagen).rectangle((40, 20, 69, 39), fill=TINTA)
    return imagen


@pytest.mark.parametrize("modo", ["RGB", "RGBA", "L", "1", "P"])
def test_devuelve_escala_de_grises_con_el_mismo_tamano(modo):
    resultado = preprocesar_pagina(Image.new(modo, (30, 20)))

    assert resultado.mode == "L"
    assert resultado.size == (30, 20)


def test_la_salida_es_solo_blanco_y_negro():
    resultado = preprocesar_pagina(_pagina_con_bloque_oscuro().convert("RGB"))

    histograma = resultado.histogram()
    assert sum(histograma[1:255]) == 0  # ningún gris intermedio
    assert histograma[0] > 0  # hay negro (el bloque)
    assert histograma[255] > 0  # hay blanco (el fondo)


def test_separa_el_texto_del_fondo():
    resultado = preprocesar_pagina(_pagina_con_bloque_oscuro())

    assert resultado.getpixel((5, 5)) == 255  # fondo -> blanco
    assert resultado.getpixel((55, 30)) == 0  # bloque oscuro -> negro


def test_elimina_el_ruido_de_puntos_aislados():
    pagina = _pagina_con_bloque_oscuro()
    pagina.putpixel((10, 10), 0)  # punto negro aislado sobre el fondo
    pagina.putpixel((50, 25), 255)  # punto blanco aislado dentro del bloque oscuro

    resultado = preprocesar_pagina(pagina)

    assert resultado.getpixel((10, 10)) == 255  # el punto negro desapareció
    assert resultado.getpixel((50, 25)) == 0  # el agujero blanco se rellenó


def test_una_imagen_uniforme_no_falla_y_queda_en_blanco_y_negro():
    resultado = preprocesar_pagina(Image.new("RGB", (20, 20), (128, 128, 128)))

    histograma = resultado.histogram()
    assert sum(histograma[1:255]) == 0
    assert sum(histograma) == 20 * 20


def test_no_modifica_la_imagen_original():
    pagina = _pagina_con_bloque_oscuro()
    antes = pagina.tobytes()

    preprocesar_pagina(pagina)

    assert pagina.tobytes() == antes


def test_otsu_encuentra_un_umbral_entre_dos_grupos():
    histograma = [0] * 256
    histograma[50] = 100  # tinta
    histograma[200] = 100  # papel

    umbral = calcular_umbral_otsu(histograma)

    assert 50 <= umbral < 200


@pytest.mark.parametrize("nivel_unico", [None, 0, 128, 255])
def test_otsu_sin_dos_grupos_devuelve_cero(nivel_unico):
    histograma = [0] * 256
    if nivel_unico is not None:
        histograma[nivel_unico] = 400

    assert calcular_umbral_otsu(histograma) == 0


def test_binarizar_manda_a_blanco_solo_lo_que_supera_el_umbral():
    imagen = Image.new("L", (4, 1))
    for x, nivel in enumerate((0, 100, 101, 255)):
        imagen.putpixel((x, 0), nivel)

    resultado = binarizar(imagen, 100)

    assert [resultado.getpixel((x, 0)) for x in range(4)] == [0, 0, 255, 255]
