"""tests/infrastructure/ocr/test_lector_regiones.py — recorte y lectura de regiones, con Tesseract simulado."""

import pytest
from PIL import Image

from src.infrastructure.ocr.lector_regiones import (
    ConfiguracionLectura,
    recortar_region,
)
from src.infrastructure.ocr.localizador_regiones import Caja


def _imagen_con_pixeles_distintos(ancho: int = 40, alto: int = 30, modo: str = "L") -> Image.Image:
    """Cada píxel (x, y) vale un número distinto y determinista, para comprobar el recorte exacto."""
    imagen = Image.new("L", (ancho, alto))
    imagen.putdata([(x * 7 + y * 13) % 256 for y in range(alto) for x in range(ancho)])
    return imagen.convert(modo)


def test_el_recorte_tiene_exactamente_los_pixeles_de_la_caja():
    imagen = _imagen_con_pixeles_distintos()

    recorte, efectiva = recortar_region(imagen, Caja(5, 3, 15, 10))

    assert efectiva == Caja(5, 3, 15, 10)
    assert recorte.size == (10, 7)
    assert recorte.getpixel((0, 0)) == imagen.getpixel((5, 3))
    assert recorte.getpixel((9, 6)) == imagen.getpixel((14, 9))
    assert recorte.tobytes() == bytes(imagen.getpixel((x, y)) for y in range(3, 10) for x in range(5, 15))


def test_el_recorte_es_una_copia_y_no_modifica_la_imagen_original():
    imagen = _imagen_con_pixeles_distintos()
    antes = imagen.tobytes()

    recorte, _ = recortar_region(imagen, Caja(0, 0, 10, 10))
    recorte.putpixel((0, 0), 255 - recorte.getpixel((0, 0)))

    assert imagen.tobytes() == antes


def test_una_caja_que_sobresale_se_acota_a_la_imagen_y_se_informa_la_caja_efectiva():
    imagen = _imagen_con_pixeles_distintos(40, 30)

    recorte, efectiva = recortar_region(imagen, Caja(-5, -2, 50, 10))

    assert efectiva == Caja(0, 0, 40, 10)
    assert recorte.size == (40, 10)


@pytest.mark.parametrize(
    "caja",
    [
        Caja(10, 10, 10, 20),  # ancho cero
        Caja(10, 10, 20, 10),  # alto cero
        Caja(20, 10, 10, 20),  # invertida en x
        Caja(10, 20, 20, 10),  # invertida en y
    ],
)
def test_una_caja_vacia_o_invertida_se_rechaza(caja):
    with pytest.raises(ValueError, match="positivos"):
        recortar_region(_imagen_con_pixeles_distintos(), caja)


@pytest.mark.parametrize(
    "caja", [Caja(40, 0, 50, 10), Caja(0, 30, 10, 40), Caja(-20, -20, 0, 0), Caja(100, 100, 120, 120)]
)
def test_una_caja_totalmente_fuera_de_la_imagen_se_rechaza(caja):
    with pytest.raises(ValueError, match="fuera de la imagen"):
        recortar_region(_imagen_con_pixeles_distintos(40, 30), caja)


def test_una_imagen_sin_dimensiones_positivas_se_rechaza():
    with pytest.raises(ValueError, match="ancho y alto positivos"):
        recortar_region(Image.new("L", (0, 0)), Caja(0, 0, 10, 10))


def test_los_valores_por_defecto_son_los_aprobados():
    configuracion = ConfiguracionLectura()

    assert configuracion.escala == 3
    assert configuracion.modo_segmentacion == 7
    assert configuracion.caracteres_permitidos is None  # la lista blanca está apagada
    assert configuracion.borde_px == 20
    assert configuracion.opciones_tesseract == "--psm 7"


def test_la_lista_blanca_se_agrega_a_las_opciones_de_tesseract():
    configuracion = ConfiguracionLectura(modo_segmentacion=6, caracteres_permitidos="0123456789,.")

    assert configuracion.opciones_tesseract == "--psm 6 -c tessedit_char_whitelist=0123456789,."


@pytest.mark.parametrize(
    "argumentos",
    [
        {"escala": 0},
        {"escala": 9},
        {"escala": 2.5},
        {"escala": True},
        {"escala": "3"},
        {"modo_segmentacion": 2},
        {"modo_segmentacion": 14},
        {"modo_segmentacion": 7.0},
        {"borde_px": -1},
        {"borde_px": 201},
        {"borde_px": None},
        {"caracteres_permitidos": ""},
        {"caracteres_permitidos": 123},
        {"caracteres_permitidos": "0 1"},
        {"caracteres_permitidos": "0'1"},
        {"caracteres_permitidos": 'a"b'},
        {"caracteres_permitidos": "a\\b"},
        {"caracteres_permitidos": "12\x003"},  # NUL: rompería la ejecución de Tesseract
        {"caracteres_permitidos": "12\n3"},
        {"caracteres_permitidos": "12\t3"},
        {"caracteres_permitidos": "12\x073"},  # carácter de control
        {"caracteres_permitidos": "12​3"},  # espacio de ancho cero: invisible
    ],
)
def test_una_configuracion_invalida_se_rechaza(argumentos):
    with pytest.raises(ValueError):
        ConfiguracionLectura(**argumentos)


@pytest.mark.parametrize(
    "argumentos",
    [
        {"escala": 1},
        {"escala": 8},
        {"borde_px": 0},
        {"borde_px": 200},
        {"caracteres_permitidos": "0123456789.,/-"},
        {"caracteres_permitidos": "áéñ°$%"},  # imprimibles no ASCII
    ],
)
def test_los_limites_de_la_configuracion_son_validos(argumentos):
    ConfiguracionLectura(**argumentos)
