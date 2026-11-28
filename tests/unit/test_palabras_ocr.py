"""tests/unit/test_palabras_ocr.py — Las palabras de Tesseract con su caja, a partir de la salida de `image_to_data`.

Los datos son artificiales: no se ejecuta Tesseract.
"""

import copy

import pytest

from src.infrastructure.ocr.extractor_texto_ocr import _confianzas_de_palabras, _reconstruir_lineas
from src.infrastructure.ocr.palabras_ocr import PalabraOcr, palabras_desde_datos

COLUMNAS = ("text", "left", "top", "width", "height", "conf", "block_num", "par_num", "line_num")


def _datos(*filas):
    """Arma el diccionario de `image_to_data`. Cada fila es (texto, left, top, width, height, conf, bloque, parr., línea)."""
    return {nombre: [fila[i] for fila in filas] for i, nombre in enumerate(COLUMNAS)}


ESTRUCTURA = ("", 0, 0, 800, 600, -1, 1, 0, 0)  # fila de página/bloque: sin texto y con confianza -1


def test_convierte_cada_palabra_con_su_caja_su_confianza_y_su_agrupacion():
    datos = _datos(ESTRUCTURA, ("Total", 100, 200, 60, 20, 93, 2, 3, 4))

    assert palabras_desde_datos(datos) == [
        PalabraOcr("Total", izquierda=100, arriba=200, ancho=60, alto=20, confianza=93.0, bloque=2, parrafo=3, linea=4)
    ]


def test_omite_las_filas_estructurales_y_las_de_texto_vacio_o_en_blanco():
    datos = _datos(ESTRUCTURA, ("hola", 10, 10, 40, 12, 90, 1, 1, 1), ("   ", 60, 10, 20, 12, 30, 1, 1, 1))

    assert [p.texto for p in palabras_desde_datos(datos)] == ["hola"]


def test_omite_las_palabras_con_confianza_negativa():
    datos = _datos(("fantasma", 10, 10, 40, 12, -1, 1, 1, 1), ("real", 60, 10, 40, 12, 0, 1, 1, 1))

    assert [p.texto for p in palabras_desde_datos(datos)] == ["real"]  # una confianza de 0 sí es una palabra


@pytest.mark.parametrize("confianza", [float("nan"), "nan"], ids=["float", "texto"])
def test_omite_las_palabras_con_confianza_nan_igual_que_el_extractor(confianza):
    datos = _datos(("dudosa", 10, 10, 40, 12, confianza, 1, 1, 1), ("real", 60, 10, 40, 12, 90, 1, 1, 1))

    assert [p.texto for p in palabras_desde_datos(datos)] == ["real"]
    assert [p.confianza for p in palabras_desde_datos(datos)] == _confianzas_de_palabras(datos)  # misma regla


def test_quita_los_espacios_alrededor_del_texto():
    assert palabras_desde_datos(_datos((" hola ", 10, 10, 40, 12, 90, 1, 1, 1)))[0].texto == "hola"


def test_conserva_el_orden_de_lectura_de_tesseract():
    datos = _datos(
        ("B", 300, 10, 10, 10, 90, 1, 1, 1), ("A", 100, 50, 10, 10, 90, 1, 1, 2), ("C", 50, 90, 10, 10, 90, 2, 1, 1)
    )

    assert [p.texto for p in palabras_desde_datos(datos)] == ["B", "A", "C"]


def test_convierte_los_numeros_aunque_lleguen_como_texto_o_decimales():
    datos = _datos(("x", "10", "20", "30", "40", "91.5", "1", "2", "3"))

    palabra = palabras_desde_datos(datos)[0]

    assert (palabra.izquierda, palabra.arriba, palabra.ancho, palabra.alto) == (10, 20, 30, 40)
    assert palabra.confianza == 91.5
    assert palabra.clave_de_linea == (1, 2, 3)


def test_las_cajas_invalidas_se_conservan_tal_como_las_entrega_tesseract():
    datos = _datos(("raro", -5, 10, 0, 12, 90, 1, 1, 1))

    (palabra,) = palabras_desde_datos(datos)

    assert palabra.tiene_caja_valida is False


@pytest.mark.parametrize(
    ("izquierda", "arriba", "ancho", "alto", "valida"),
    [
        (0, 0, 1, 1, True),
        (100, 200, 60, 20, True),
        (10, 10, 0, 20, False),
        (10, 10, 60, 0, False),
        (10, 10, -5, 20, False),
        (-1, 10, 60, 20, False),
        (10, -1, 60, 20, False),
    ],
)
def test_una_caja_es_valida_con_ancho_y_alto_positivos_y_esquina_sin_negativos(izquierda, arriba, ancho, alto, valida):
    assert PalabraOcr("x", izquierda, arriba, ancho, alto, 90.0).tiene_caja_valida is valida


def test_derecha_y_abajo_se_calculan_a_partir_de_la_esquina_y_el_tamano():
    palabra = PalabraOcr("x", izquierda=100, arriba=200, ancho=60, alto=20, confianza=90.0)

    assert (palabra.derecha, palabra.abajo) == (160, 220)


def test_sin_palabras_devuelve_una_lista_vacia():
    assert palabras_desde_datos(_datos(ESTRUCTURA)) == []
    assert palabras_desde_datos(_datos()) == []


def test_columnas_de_distinto_largo_lanzan_value_error():
    datos = _datos(("hola", 10, 10, 40, 12, 90, 1, 1, 1), ("mundo", 60, 10, 40, 12, 90, 1, 1, 1))
    datos["width"] = [40]  # datos mal formados: falta una fila

    with pytest.raises(ValueError):
        palabras_desde_datos(datos)


@pytest.mark.parametrize("columna", COLUMNAS)
def test_si_falta_una_columna_lanza_key_error(columna):
    datos = _datos(("hola", 10, 10, 40, 12, 90, 1, 1, 1))
    del datos[columna]

    with pytest.raises(KeyError):
        palabras_desde_datos(datos)


def test_no_modifica_los_datos_recibidos():
    datos = _datos(ESTRUCTURA, ("hola", 10, 10, 40, 12, 90, 1, 1, 1))
    copia = copy.deepcopy(datos)

    palabras_desde_datos(datos)

    assert datos == copia


def test_las_palabras_coinciden_con_las_que_cuenta_el_extractor_para_la_confianza():
    datos = _datos(
        ESTRUCTURA,
        ("Total", 100, 200, 60, 20, 93, 1, 1, 1),
        ("   ", 170, 200, 10, 20, 40, 1, 1, 1),
        ("pagar", 180, 200, 60, 20, 88, 1, 1, 1),
        ("fantasma", 250, 200, 60, 20, -1, 1, 1, 1),
    )

    palabras = palabras_desde_datos(datos)

    assert [p.confianza for p in palabras] == _confianzas_de_palabras(datos)


def test_agrupadas_por_linea_reproducen_las_lineas_del_extractor():
    datos = _datos(
        ESTRUCTURA,
        ("FACTURA", 100, 100, 90, 20, 95, 1, 1, 1),
        ("DE", 200, 100, 30, 20, 95, 1, 1, 1),
        ("Cliente:", 100, 140, 80, 20, 95, 2, 1, 1),
        ("12345678", 190, 140, 90, 20, 95, 2, 1, 1),
        ("Total", 100, 180, 50, 20, 95, 2, 2, 1),
    )

    lineas: dict[tuple[int, int, int], list[str]] = {}
    for palabra in palabras_desde_datos(datos):
        lineas.setdefault(palabra.clave_de_linea, []).append(palabra.texto)

    assert [" ".join(textos) for textos in lineas.values()] == _reconstruir_lineas(datos)
