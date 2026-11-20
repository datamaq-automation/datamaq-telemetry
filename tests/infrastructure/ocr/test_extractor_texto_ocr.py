"""tests/infrastructure/ocr/test_extractor_texto_ocr.py — Tests de las piezas puras del extractor OCR."""

import copy

import pytest

from src.infrastructure.ocr.extractor_texto_ocr import (
    MIN_CARACTERES_TEXTO_NATIVO,
    _reconstruir_lineas,
    texto_nativo_es_insuficiente,
)


def test_el_minimo_por_defecto_es_50_caracteres():
    assert MIN_CARACTERES_TEXTO_NATIVO == 50


def test_texto_vacio_es_insuficiente():
    assert texto_nativo_es_insuficiente("") is True


@pytest.mark.parametrize("texto", ["   ", "\n\n\n", "\t \n", "\u00a0 \n"])  # el último: espacio que no se separa
def test_texto_de_solo_blancos_es_insuficiente(texto):
    assert texto_nativo_es_insuficiente(texto) is True


def test_justo_por_debajo_del_minimo_es_insuficiente():
    assert texto_nativo_es_insuficiente("a" * 49) is True


def test_justo_en_el_minimo_es_suficiente():
    assert texto_nativo_es_insuficiente("a" * 50) is False


def test_texto_largo_es_suficiente():
    assert texto_nativo_es_insuficiente("Factura de servicio eléctrico. " * 20) is False


def test_los_blancos_de_los_bordes_no_cuentan():
    assert texto_nativo_es_insuficiente("  \n" + "a" * 49 + "\n  ") is True


def test_los_blancos_del_medio_si_cuentan():
    # Regla simple (strip + len): los espacios internos suman. Es una limitación conocida y aceptada.
    assert texto_nativo_es_insuficiente("a" + " " * 60 + "b") is False


def test_el_minimo_es_configurable():
    assert texto_nativo_es_insuficiente("a" * 9, min_caracteres=10) is True
    assert texto_nativo_es_insuficiente("a" * 10, min_caracteres=10) is False
    assert texto_nativo_es_insuficiente("a" * 60, min_caracteres=100) is True  # con el valor por defecto alcanzaría


def test_cuenta_caracteres_y_no_bytes():
    assert len("ñ" * 50) == 50 and len(("ñ" * 50).encode()) == 100  # 50 caracteres, 100 bytes
    assert texto_nativo_es_insuficiente("ñ" * 50) is False


@pytest.mark.parametrize("minimo", [0, -1])
def test_minimo_invalido_es_un_error_de_uso(minimo):
    with pytest.raises(ValueError, match="min_caracteres"):
        texto_nativo_es_insuficiente("a" * 100, min_caracteres=minimo)


def _datos(*filas):
    """Arma el diccionario de `pytesseract.image_to_data` con las columnas que usa el extractor.

    Cada fila es (texto, block_num, par_num, line_num, conf).
    """
    columnas = ("text", "block_num", "par_num", "line_num", "conf")
    return {nombre: [fila[i] for fila in filas] for i, nombre in enumerate(columnas)}


def test_junta_las_palabras_de_una_linea_con_un_espacio():
    datos = _datos(("Cliente:", 1, 1, 1, 93), ("12345678", 1, 1, 1, 91))

    assert _reconstruir_lineas(datos) == ["Cliente: 12345678"]


def test_devuelve_una_cadena_por_linea_en_orden_de_aparicion():
    datos = _datos(
        ("EDENOR", 1, 1, 1, 91),
        ("FACTURA", 1, 1, 2, 91),
        ("DE", 1, 1, 2, 93),
        ("Cliente:", 2, 1, 1, 93),
    )

    assert _reconstruir_lineas(datos) == ["EDENOR", "FACTURA DE", "Cliente:"]


def test_line_num_solo_no_alcanza_para_separar_lineas():
    # Las tres palabras tienen line_num = 1, pero están en bloques o párrafos distintos: son tres líneas.
    datos = _datos(("A", 1, 1, 1, 90), ("B", 1, 2, 1, 90), ("C", 2, 1, 1, 90))

    assert _reconstruir_lineas(datos) == ["A", "B", "C"]


def test_ignora_las_filas_sin_texto():
    datos = _datos(("", 1, 0, 0, -1), ("", 1, 1, 0, -1), ("hola", 1, 1, 1, 90), ("   ", 1, 1, 1, 10))

    assert _reconstruir_lineas(datos) == ["hola"]


def test_quita_los_espacios_alrededor_de_cada_palabra():
    datos = _datos((" hola ", 1, 1, 1, 90), ("mundo  ", 1, 1, 1, 90))

    assert _reconstruir_lineas(datos) == ["hola mundo"]


def test_sin_palabras_devuelve_una_lista_vacia():
    assert _reconstruir_lineas(_datos(("", 1, 0, 0, -1))) == []
    assert _reconstruir_lineas(_datos()) == []


def test_columnas_de_distinto_largo_lanzan_value_error():
    datos = _datos(("hola", 1, 1, 1, 90), ("mundo", 1, 1, 1, 90))
    datos["line_num"] = [1]  # datos mal formados: falta una fila

    with pytest.raises(ValueError):
        _reconstruir_lineas(datos)


def test_si_falta_una_columna_lanza_key_error():
    datos = _datos(("hola", 1, 1, 1, 90))
    del datos["line_num"]

    with pytest.raises(KeyError):
        _reconstruir_lineas(datos)


def test_no_modifica_los_datos_recibidos():
    datos = _datos(("hola", 1, 1, 1, 90), ("mundo", 1, 1, 2, 90))
    copia = copy.deepcopy(datos)

    _reconstruir_lineas(datos)

    assert datos == copia


def test_reconstruye_la_estructura_real_que_entrega_tesseract():
    # Primeras filas de una salida real de `image_to_data` sobre una factura sintética: antes de cada palabra hay
    # filas estructurales (página, bloque, párrafo y línea) con el texto vacío y confianza -1.
    columnas = ("level", "page_num", "block_num", "par_num", "line_num", "word_num", "conf", "text")
    filas = [
        (1, 1, 0, 0, 0, 0, -1, ""),
        (2, 1, 1, 0, 0, 0, -1, ""),
        (3, 1, 1, 1, 0, 0, -1, ""),
        (4, 1, 1, 1, 1, 0, -1, ""),
        (5, 1, 1, 1, 1, 1, 91, "EDENOR"),
        (4, 1, 1, 1, 2, 0, -1, ""),
        (5, 1, 1, 1, 2, 1, 91, "FACTURA"),
        (5, 1, 1, 1, 2, 2, 93, "DE"),
        (5, 1, 1, 1, 2, 3, 92, "SERVICIO"),
        (5, 1, 1, 1, 2, 4, 91, "ELECTRICO"),
        (2, 1, 2, 0, 0, 0, -1, ""),
        (3, 1, 2, 1, 0, 0, -1, ""),
        (4, 1, 2, 1, 1, 0, -1, ""),
        (5, 1, 2, 1, 1, 1, 93, "Cliente:"),
    ]
    datos = {nombre: [fila[i] for fila in filas] for i, nombre in enumerate(columnas)}

    assert _reconstruir_lineas(datos) == ["EDENOR", "FACTURA DE SERVICIO ELECTRICO", "Cliente:"]
