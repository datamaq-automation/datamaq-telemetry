"""tests/unit/test_correccion_inclinacion.py — Tests de la estimación y corrección de la inclinación de una página.

Las páginas son sintéticas y se dibujan con rectángulos (palabras) en lugar de texto, para no depender de
ninguna fuente. Todo es determinista: no se usa Tesseract ni se miden tiempos.

Convención de signos (la de `Image.rotate`): si la página se gira +2° (antihorario), la corrección es -2°.
"""

import random

import pytest
from PIL import Image, ImageDraw

from src.infrastructure.ocr.correccion_inclinacion import calcular_angulo_correccion, girar_imagen

TOLERANCIA_GRADOS = 0.3
ANCHO, ALTO = 1200, 1600
ANCHOS_DE_PALABRA = (90, 150, 60, 200, 110, 70, 170, 95)


def _pagina_de_texto(tinta: int = 0, fondo: int = 255, lineas: int = 12) -> Image.Image:
    """Página con `lineas` renglones de "palabras" (rectángulos) bien horizontales."""
    pagina = Image.new("L", (ANCHO, ALTO), fondo)
    lapiz = ImageDraw.Draw(pagina)
    for numero in range(lineas):
        y = 100 + 110 * numero
        x = 100
        for indice in range(10):
            ancho = ANCHOS_DE_PALABRA[(numero + indice) % len(ANCHOS_DE_PALABRA)]
            if x + ancho > ANCHO - 100:
                break
            lapiz.rectangle((x, y, x + ancho, y + 22), fill=tinta)
            x += ancho + 30
    return pagina


def _inclinar(pagina: Image.Image, grados: float) -> Image.Image:
    """Gira la página como lo haría un escaneo torcido (antihorario si `grados` es positivo)."""
    return pagina.rotate(grados, resample=Image.Resampling.BICUBIC, fillcolor=255)


# --- Estimación -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("inclinacion", [1.0, 3.0, -1.0, -3.0])
def test_el_angulo_de_correccion_tiene_el_signo_contrario_a_la_inclinacion(inclinacion):
    angulo = calcular_angulo_correccion(_inclinar(_pagina_de_texto(), inclinacion))

    assert angulo * inclinacion < 0
    assert angulo == pytest.approx(-inclinacion, abs=TOLERANCIA_GRADOS)


@pytest.mark.parametrize("inclinacion", [1.0, 3.0, -1.0, -3.0])
def test_girar_con_el_angulo_estimado_endereza_la_pagina(inclinacion):
    inclinada = _inclinar(_pagina_de_texto(), inclinacion)

    corregida = girar_imagen(inclinada, calcular_angulo_correccion(inclinada))

    assert calcular_angulo_correccion(corregida) == 0.0  # lo que queda es menor que la inclinación mínima


def test_una_pagina_derecha_no_se_corrige():
    assert calcular_angulo_correccion(_pagina_de_texto()) == 0.0


@pytest.mark.parametrize("inclinacion", [0.2, -0.2])
def test_una_inclinacion_menor_que_la_minima_no_se_corrige(inclinacion):
    assert calcular_angulo_correccion(_inclinar(_pagina_de_texto(), inclinacion)) == 0.0


@pytest.mark.parametrize("inclinacion", [6.0, 8.0, -8.0, 12.0, -12.0])
def test_una_inclinacion_fuera_del_rango_no_se_corrige(inclinacion):
    assert calcular_angulo_correccion(_inclinar(_pagina_de_texto(), inclinacion)) == 0.0


def test_el_rango_maximo_se_puede_acotar():
    inclinada = _inclinar(_pagina_de_texto(), 3.0)

    assert calcular_angulo_correccion(inclinada, rango_maximo=1.0) == 0.0
    assert calcular_angulo_correccion(inclinada, rango_maximo=5.0) == pytest.approx(-3.0, abs=TOLERANCIA_GRADOS)


def test_la_inclinacion_minima_se_puede_subir():
    inclinada = _inclinar(_pagina_de_texto(), 2.0)

    assert calcular_angulo_correccion(inclinada, inclinacion_minima=2.5) == 0.0


def test_no_se_corrige_si_la_mejora_del_puntaje_es_insuficiente():
    inclinada = _inclinar(_pagina_de_texto(), 2.0)

    assert calcular_angulo_correccion(inclinada, mejora_minima=1000.0) == 0.0


# --- Páginas sin información suficiente -------------------------------------------------------------------------


@pytest.mark.parametrize("nivel", [255, 0, 128], ids=["blanca", "negra", "gris"])
def test_una_pagina_uniforme_no_se_corrige(nivel):
    assert calcular_angulo_correccion(Image.new("L", (ANCHO, ALTO), nivel)) == 0.0


def test_una_pagina_con_poco_texto_no_se_corrige():
    pagina = Image.new("L", (ANCHO, ALTO), 255)
    ImageDraw.Draw(pagina).rectangle((100, 100, 220, 120), fill=0)  # una sola palabra
    pagina = _inclinar(pagina, 2.0)

    assert calcular_angulo_correccion(pagina) == 0.0


def test_una_imagen_diminuta_no_falla():
    assert calcular_angulo_correccion(Image.new("L", (3, 2), 255)) == 0.0


@pytest.mark.parametrize("modo", ["RGB", "RGBA", "L", "1", "P"])
def test_acepta_cualquier_modo_de_color(modo):
    assert calcular_angulo_correccion(Image.new(modo, (40, 30))) == 0.0


# --- Ruido y bajo contraste -------------------------------------------------------------------------------------


def test_estima_bien_con_ruido_de_sal_y_pimienta():
    inclinada = _inclinar(_pagina_de_texto(), 2.0)
    azar = random.Random(1234)
    for _ in range(ANCHO * ALTO // 200):  # 0,5 % de los píxeles
        inclinada.putpixel((azar.randrange(ANCHO), azar.randrange(ALTO)), azar.choice((0, 255)))

    assert calcular_angulo_correccion(inclinada) == pytest.approx(-2.0, abs=TOLERANCIA_GRADOS)


def test_estima_bien_con_bajo_contraste():
    # Texto gris (150) sobre papel gris claro (190): casi sin contraste, pero el análisis lo estira primero.
    inclinada = _pagina_de_texto(tinta=150, fondo=190).rotate(2.0, resample=Image.Resampling.BICUBIC, fillcolor=190)

    assert calcular_angulo_correccion(inclinada) == pytest.approx(-2.0, abs=TOLERANCIA_GRADOS)


# --- Giro -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("modo", ["L", "RGB", "RGBA"])
def test_girar_conserva_el_tamano_y_el_modo(modo):
    imagen = Image.new(modo, (120, 80))

    girada = girar_imagen(imagen, 2.5)

    assert girada.size == imagen.size
    assert girada.mode == imagen.mode


def test_girar_rellena_las_esquinas_con_blanco():
    girada = girar_imagen(Image.new("L", (200, 100), 0), 10.0)

    assert girada.getpixel((0, 0)) == 255
    assert girada.getpixel((100, 50)) == 0  # el centro conserva el contenido


def test_girar_con_angulo_cero_devuelve_una_copia_identica():
    imagen = _pagina_de_texto()

    copia = girar_imagen(imagen, 0)

    assert copia is not imagen
    assert copia.tobytes() == imagen.tobytes()


def test_girar_un_angulo_positivo_gira_en_sentido_antihorario():
    imagen = Image.new("L", (101, 101), 255)
    ImageDraw.Draw(imagen).rectangle((80, 48, 100, 52), fill=0)  # barra horizontal a la derecha del centro

    girada = girar_imagen(imagen, 90)

    assert girada.getpixel((50, 10)) == 0  # antihorario: lo que estaba a la derecha pasa a estar arriba


@pytest.mark.parametrize("llamada", ["calcular", "girar"])
def test_no_modifica_la_imagen_original(llamada):
    imagen = _inclinar(_pagina_de_texto(), 2.0)
    antes = imagen.tobytes()

    if llamada == "calcular":
        calcular_angulo_correccion(imagen)
    else:
        girar_imagen(imagen, -2.0)

    assert imagen.tobytes() == antes


# --- Errores de uso ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "parametros",
    [{"rango_maximo": 0}, {"rango_maximo": -1}, {"inclinacion_minima": -0.1}, {"mejora_minima": 0.9}],
)
def test_los_parametros_fuera_de_rango_se_rechazan(parametros):
    with pytest.raises(ValueError):
        calcular_angulo_correccion(_pagina_de_texto(), **parametros)
