"""tests/unit/test_preprocesador_imagen.py — Tests del preprocesamiento de páginas antes del OCR."""

import random

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from src.infrastructure.ocr.correccion_inclinacion import calcular_angulo_correccion
from src.infrastructure.ocr.preprocesador_imagen import (
    binarizar,
    binarizar_adaptativa,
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


# --- Regresión: el comportamiento por defecto no cambia ----------------------------------------------------------


def test_con_las_opciones_nuevas_apagadas_el_resultado_es_el_de_siempre():
    pagina = _pagina_con_tres_tonos()

    explicito = preprocesar_pagina(pagina, corregir_inclinacion=False, binarizacion_adaptativa=False)

    assert explicito.tobytes() == preprocesar_pagina(pagina).tobytes()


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


# --- Binarización adaptativa ------------------------------------------------------------------------------------

ANCHO, ALTO = 600, 400
PALABRAS = (45, 75, 30, 100, 55, 35, 85, 48)


def _pagina_con_texto() -> tuple[Image.Image, Image.Image]:
    """Página de 600x400 con renglones de "palabras" (rectángulos) y su máscara de tinta (255 donde hay texto)."""
    pagina = Image.new("L", (ANCHO, ALTO), 235)
    mascara = Image.new("L", (ANCHO, ALTO), 0)
    for numero in range(7):
        y = 30 + 50 * numero
        x = 40
        for ancho in PALABRAS:
            if x + ancho > ANCHO - 40:
                break
            ImageDraw.Draw(pagina).rectangle((x, y, x + ancho, y + 11), fill=50)
            ImageDraw.Draw(mascara).rectangle((x, y, x + ancho, y + 11), fill=255)
            x += ancho + 15
    return pagina, mascara


def _con_sombra(pagina: Image.Image) -> Image.Image:
    """Oscurece la página de forma progresiva, de un lado al otro (como una sombra o una luz desigual)."""
    degradado = Image.linear_gradient("L").rotate(90).resize(pagina.size).point(lambda v: int(64 + v * 191 / 255))
    return ImageChops.multiply(pagina, degradado)


def _con_ruido(pagina: Image.Image, amplitud: int, semilla: int = 7) -> Image.Image:
    """Suma a cada píxel un ruido uniforme de ±`amplitud` niveles (determinista: usa una semilla fija)."""
    azar = random.Random(semilla)
    ruido = Image.frombytes("L", pagina.size, bytes(azar.randrange(2 * amplitud + 1) for _ in range(ANCHO * ALTO)))
    return ImageChops.add(pagina, ruido, scale=1, offset=-amplitud)


def _medir_tinta(binaria: Image.Image, mascara: Image.Image) -> tuple[float, float]:
    """(fracción de la tinta que quedó negra, fracción de los píxeles negros que NO son tinta)."""
    negros = binaria.histogram()[0]
    tinta = mascara.histogram()[255]
    pares = zip(binaria.tobytes(), mascara.tobytes(), strict=True)
    tinta_negra = sum(1 for valor, tinta_real in pares if valor == 0 and tinta_real)
    return tinta_negra / tinta, (negros - tinta_negra) / max(negros, 1)


def test_la_binarizacion_adaptativa_devuelve_solo_blanco_y_negro_del_mismo_tamano():
    pagina, _ = _pagina_con_texto()

    resultado = binarizar_adaptativa(pagina)

    assert resultado.mode == "L"
    assert resultado.size == pagina.size
    histograma = resultado.histogram()
    assert sum(histograma[1:255]) == 0
    assert histograma[0] > 0
    assert histograma[255] > 0


def test_la_binarizacion_adaptativa_deja_el_texto_negro_y_el_papel_blanco():
    pagina, mascara = _pagina_con_texto()

    recuperada, ruido = _medir_tinta(binarizar_adaptativa(pagina), mascara)

    assert recuperada >= 0.95
    assert ruido <= 0.01


def test_con_una_sombra_otsu_pierde_el_texto_y_la_adaptativa_no():
    pagina, mascara = _pagina_con_texto()
    con_sombra = _con_ruido(_con_sombra(pagina), 0)

    _, ruido_otsu = _medir_tinta(preprocesar_pagina(con_sombra, aplicar_otsu=True), mascara)
    recuperada, ruido_adaptativa = _medir_tinta(preprocesar_pagina(con_sombra, binarizacion_adaptativa=True), mascara)

    assert ruido_otsu > 0.5  # más de la mitad de lo que Otsu pone en negro es la sombra, no texto
    assert recuperada >= 0.9
    assert ruido_adaptativa <= 0.02


def test_la_binarizacion_adaptativa_con_ruido_deja_pocas_manchas():
    pagina, mascara = _pagina_con_texto()
    ruidosa = _con_ruido(_con_sombra(pagina), 40)

    recuperada, ruido = _medir_tinta(preprocesar_pagina(ruidosa, binarizacion_adaptativa=True), mascara)

    assert recuperada >= 0.9
    assert ruido <= 0.15  # el filtro de mediana previo elimina casi todo el grano


def test_subir_el_margen_adaptativo_reduce_las_manchas_a_costa_del_texto():
    pagina, mascara = _pagina_con_texto()
    ruidosa = _con_ruido(_con_sombra(pagina), 40)

    recuperada_baja, ruido_bajo = _medir_tinta(
        preprocesar_pagina(ruidosa, binarizacion_adaptativa=True, margen_adaptativo=18), mascara
    )
    recuperada_alta, ruido_alto = _medir_tinta(
        preprocesar_pagina(ruidosa, binarizacion_adaptativa=True, margen_adaptativo=45), mascara
    )

    assert ruido_alto <= ruido_bajo
    assert recuperada_alta <= recuperada_baja


def test_la_binarizacion_adaptativa_de_una_pagina_uniforme_es_toda_blanca():
    resultado = binarizar_adaptativa(Image.new("L", (50, 40), 128))

    assert resultado.getextrema() == (255, 255)


def test_la_binarizacion_adaptativa_elimina_el_ruido_de_puntos_aislados():
    pagina = Image.new("L", (80, 60), 255)
    pagina.putpixel((20, 20), 0)  # un punto negro aislado: el filtro de mediana lo borra antes de binarizar

    resultado = preprocesar_pagina(pagina, binarizacion_adaptativa=True)

    assert resultado.getextrema() == (255, 255)


def test_la_binarizacion_adaptativa_no_modifica_la_imagen_original():
    pagina, _ = _pagina_con_texto()
    antes = pagina.tobytes()

    binarizar_adaptativa(pagina)
    preprocesar_pagina(pagina, binarizacion_adaptativa=True)

    assert pagina.tobytes() == antes


def test_la_binarizacion_adaptativa_acepta_cualquier_modo_de_color():
    for modo in ("RGB", "RGBA", "L", "1", "P"):
        resultado = binarizar_adaptativa(Image.new(modo, (30, 20)))

        assert resultado.mode == "L"
        assert resultado.size == (30, 20)


@pytest.mark.parametrize("parametros", [{"radio": 0}, {"radio": -3}, {"margen": -1}, {"margen": 256}])
def test_la_binarizacion_adaptativa_rechaza_parametros_fuera_de_rango(parametros):
    with pytest.raises(ValueError):
        binarizar_adaptativa(Image.new("L", (10, 10)), **parametros)


def test_otsu_y_la_binarizacion_adaptativa_son_excluyentes():
    with pytest.raises(ValueError, match="excluyentes"):
        preprocesar_pagina(_pagina_con_bloque_oscuro(), aplicar_otsu=True, binarizacion_adaptativa=True)


def test_las_opciones_nuevas_solo_se_aceptan_por_nombre():
    with pytest.raises(TypeError):
        preprocesar_pagina(_pagina_con_bloque_oscuro(), False, True)


# --- Corrección de inclinación dentro del preprocesamiento -------------------------------------------------------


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


def test_la_correccion_de_inclinacion_se_combina_con_las_binarizaciones():
    inclinada = _pagina_con_renglones().rotate(2.0, resample=Image.Resampling.BICUBIC, fillcolor=255)

    for opciones in ({"aplicar_otsu": True}, {"binarizacion_adaptativa": True}):
        resultado = preprocesar_pagina(inclinada, corregir_inclinacion=True, **opciones)

        histograma = resultado.histogram()
        assert sum(histograma[1:255]) == 0  # solo blanco y negro
        assert histograma[0] > 0
