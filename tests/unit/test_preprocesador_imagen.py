"""tests/unit/test_preprocesador_imagen.py — Tests del preprocesamiento de páginas antes del OCR."""

import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from src.infrastructure.ocr.correccion_inclinacion import calcular_angulo_correccion
from src.infrastructure.ocr.preprocesador_imagen import (
    binarizar,
    calcular_umbral_otsu,
    preprocesar_pagina,
)

FONDO = 200  # gris claro: el "papel"


TINTA = 40  # gris oscuro: el "texto"


GRIS_MEDIO = 120  # un tono intermedio (por ejemplo, un sello o una línea de tabla)


# Los tests que valen para las dos variantes se ejecutan una vez sin Otsu (por defecto) y otra con Otsu.
AMBAS_VARIANTES = pytest.mark.parametrize("aplicar_otsu", [False, True], ids=["sin_otsu", "con_otsu"])


def _pagina_con_bloque_oscuro() -> Image.Image:
    """Página sintética de 100x60: fondo gris claro y un bloque oscuro de 30x20 que simula texto."""
    imagen = Image.new("L", (100, 60), FONDO)
    ImageDraw.Draw(imagen).rectangle((40, 20, 69, 39), fill=TINTA)
    return imagen


def _pagina_con_tres_tonos() -> Image.Image:
    """Como la anterior, más una franja de gris medio de 15x10 (hay tonos entre el negro y el blanco)."""
    imagen = _pagina_con_bloque_oscuro()
    ImageDraw.Draw(imagen).rectangle((5, 5, 19, 14), fill=GRIS_MEDIO)
    return imagen


@AMBAS_VARIANTES
@pytest.mark.parametrize("modo", ["RGB", "RGBA", "L", "1", "P"])
def test_devuelve_escala_de_grises_con_el_mismo_tamano(modo, aplicar_otsu):
    resultado = preprocesar_pagina(Image.new(modo, (30, 20)), aplicar_otsu=aplicar_otsu)

    assert resultado.mode == "L"
    assert resultado.size == (30, 20)


def test_por_defecto_conserva_los_tonos_de_gris():
    resultado = preprocesar_pagina(_pagina_con_tres_tonos())

    histograma = resultado.histogram()
    assert sum(histograma[1:255]) > 0  # sigue habiendo grises intermedios: no se binarizó
    assert histograma[0] > 0
    assert histograma[255] > 0


def test_con_otsu_la_salida_es_solo_blanco_y_negro():
    resultado = preprocesar_pagina(_pagina_con_tres_tonos(), aplicar_otsu=True)

    histograma = resultado.histogram()
    assert sum(histograma[1:255]) == 0  # ningún gris intermedio
    assert histograma[0] > 0  # hay negro
    assert histograma[255] > 0  # hay blanco


def test_por_defecto_equivale_a_grises_autocontraste_y_mediana():
    pagina = _pagina_con_tres_tonos().convert("RGB")

    esperado = ImageOps.autocontrast(ImageOps.grayscale(pagina)).filter(ImageFilter.MedianFilter(size=3))

    resultado = preprocesar_pagina(pagina)
    assert resultado.mode == esperado.mode
    assert resultado.tobytes() == esperado.tobytes()


def test_con_otsu_equivale_a_binarizar_la_variante_por_defecto():
    pagina = _pagina_con_tres_tonos()

    sin_otsu = preprocesar_pagina(pagina)
    esperado = binarizar(sin_otsu, calcular_umbral_otsu(sin_otsu.histogram()))

    assert preprocesar_pagina(pagina, aplicar_otsu=True).tobytes() == esperado.tobytes()


def test_aplicar_otsu_solo_se_acepta_por_nombre():
    with pytest.raises(TypeError):
        preprocesar_pagina(_pagina_con_bloque_oscuro(), True)


@AMBAS_VARIANTES
def test_separa_el_texto_del_fondo(aplicar_otsu):
    resultado = preprocesar_pagina(_pagina_con_bloque_oscuro(), aplicar_otsu=aplicar_otsu)

    assert resultado.getpixel((5, 5)) == 255  # fondo -> blanco
    assert resultado.getpixel((55, 30)) == 0  # bloque oscuro -> negro


@AMBAS_VARIANTES
def test_elimina_el_ruido_de_puntos_aislados(aplicar_otsu):
    pagina = _pagina_con_bloque_oscuro()
    pagina.putpixel((10, 10), 0)  # punto negro aislado sobre el fondo
    pagina.putpixel((50, 25), 255)  # punto blanco aislado dentro del bloque oscuro

    resultado = preprocesar_pagina(pagina, aplicar_otsu=aplicar_otsu)

    assert resultado.getpixel((10, 10)) == resultado.getpixel((5, 5))  # quedó igual que el fondo
    assert resultado.getpixel((50, 25)) == resultado.getpixel((55, 30))  # quedó igual que el bloque


@AMBAS_VARIANTES
def test_una_imagen_uniforme_no_falla(aplicar_otsu):
    resultado = preprocesar_pagina(Image.new("RGB", (20, 20), (128, 128, 128)), aplicar_otsu=aplicar_otsu)

    assert resultado.mode == "L"
    assert sum(resultado.histogram()) == 20 * 20


@AMBAS_VARIANTES
def test_no_modifica_la_imagen_original(aplicar_otsu):
    pagina = _pagina_con_bloque_oscuro()
    antes = pagina.tobytes()

    preprocesar_pagina(pagina, aplicar_otsu=aplicar_otsu)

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


@pytest.mark.parametrize("aplicar_otsu", [False, True], ids=["sin_otsu", "con_otsu"])
def test_las_opciones_nuevas_apagadas_no_cambian_a_otsu(aplicar_otsu):
    pagina = _pagina_con_tres_tonos()

    resultado = preprocesar_pagina(pagina, aplicar_otsu=aplicar_otsu, corregir_inclinacion=False)

    assert resultado.tobytes() == preprocesar_pagina(pagina, aplicar_otsu=aplicar_otsu).tobytes()


def test_el_bajo_contraste_se_estira_a_todo_el_rango():
    pagina = Image.new("L", (100, 60), 190)  # papel gris claro
    ImageDraw.Draw(pagina).rectangle((40, 20, 69, 39), fill=150)  # texto gris, casi sin contraste

    resultado = preprocesar_pagina(pagina)

    assert pagina.getextrema() == (150, 190)
    assert resultado.getextrema() == (0, 255)


def test_las_opciones_nuevas_solo_se_aceptan_por_nombre():
    with pytest.raises(TypeError):
        preprocesar_pagina(_pagina_con_bloque_oscuro(), False, True)


def _pagina_con_renglones() -> Image.Image:
    pagina = Image.new("L", (1200, 1600), 255)
    lapiz = ImageDraw.Draw(pagina)
    for numero in range(12):
        x = 100
        for ancho in (90, 150, 60, 200, 110, 70, 170, 95):
            if x + ancho > 1100:
                break
            lapiz.rectangle((x, 100 + 110 * numero, x + ancho, 122 + 110 * numero), fill=0)
            x += ancho + 30
    return pagina


def test_una_pagina_derecha_no_cambia_con_la_correccion_de_inclinacion():
    pagina = _pagina_con_renglones()

    corregida = preprocesar_pagina(pagina, corregir_inclinacion=True)

    assert corregida.tobytes() == preprocesar_pagina(pagina).tobytes()  # no la degrada


@pytest.mark.parametrize("inclinacion", [2.0, -2.0])
def test_una_pagina_inclinada_se_endereza_con_la_correccion_de_inclinacion(inclinacion):
    inclinada = _pagina_con_renglones().rotate(inclinacion, resample=Image.Resampling.BICUBIC, fillcolor=255)

    sin_corregir = preprocesar_pagina(inclinada)
    corregida = preprocesar_pagina(inclinada, corregir_inclinacion=True)

    assert calcular_angulo_correccion(sin_corregir) == pytest.approx(-inclinacion, abs=0.3)
    assert calcular_angulo_correccion(corregida) == 0.0
    assert corregida.mode == "L"
    assert corregida.size == inclinada.size


def test_la_correccion_de_inclinacion_no_modifica_la_imagen_original():
    inclinada = _pagina_con_renglones().rotate(2.0, resample=Image.Resampling.BICUBIC, fillcolor=255)
    antes = inclinada.tobytes()

    preprocesar_pagina(inclinada, corregir_inclinacion=True)

    assert inclinada.tobytes() == antes
