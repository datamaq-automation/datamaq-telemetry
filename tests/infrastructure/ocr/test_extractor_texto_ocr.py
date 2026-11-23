"""tests/infrastructure/ocr/test_extractor_texto_ocr.py — Tests del extractor OCR (Tesseract siempre simulado)."""

import copy
import logging
from types import SimpleNamespace

import pytest
from PIL import Image

from src.domain.telemetria.exceptions import (
    FacturaDistribuidoraIlegibleError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
)
from src.infrastructure.ocr import extractor_texto_ocr as extractor
from src.infrastructure.ocr.extractor_texto_ocr import (
    CONFIANZA_MINIMA_OCR,
    MIN_CARACTERES_OCR,
    MIN_CARACTERES_TEXTO_NATIVO,
    MIN_PROPORCION_ALFANUMERICA,
    TIMEOUT_PAGINA_S,
    TIMEOUT_TOTAL_S,
    ResultadoOcr,
    _confianzas_de_palabras,
    _reconstruir_lineas,
    _validar_resultado,
    extraer_texto_ocr,
    reconocer_texto_ocr,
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


# Factura sintética (datos ficticios) de 140 caracteres: lo suficientemente larga y limpia para ser válida.
TEXTO_FACTURA = (
    "EDENOR\nFACTURA DE SERVICIO ELECTRICO\nCliente: 12345678\nPeriodo: 11/2026\n"
    "Consumo: 1250 kWh\nTOTAL A PAGAR: $125.430,50\nVencimiento: 25/11/2026"
)


def _mensaje(texto, confianza, **umbrales):
    """Devuelve el mensaje con el que `_validar_resultado` rechaza el resultado (falla si no lo rechaza)."""
    with pytest.raises(FacturaDistribuidoraIlegibleError) as error:
        _validar_resultado(texto, confianza, **umbrales)
    return str(error.value)


def test_los_umbrales_del_ocr_son_los_aprobados_y_provisionales():
    assert MIN_CARACTERES_OCR == 100
    assert MIN_PROPORCION_ALFANUMERICA == 0.5
    assert CONFIANZA_MINIMA_OCR == 60


def test_un_resultado_valido_no_devuelve_nada():
    assert _validar_resultado(TEXTO_FACTURA, 91.7) is None


def test_texto_vacio_se_rechaza_con_un_mensaje_propio():
    assert _mensaje("", 90.0) == "El OCR no reconoció texto en el documento."


@pytest.mark.parametrize("texto", ["   ", "\n\n\n", "\t \u00a0\n"])
def test_texto_de_solo_blancos_se_rechaza_como_vacio(texto):
    assert _mensaje(texto, 90.0) == "El OCR no reconoció texto en el documento."


def test_justo_por_debajo_del_minimo_de_caracteres_se_rechaza():
    assert _mensaje("a" * 99, 90.0) == "El OCR devolvió solo 99 caracteres (mínimo 100)."


def test_justo_en_el_minimo_de_caracteres_se_acepta():
    assert _validar_resultado("a" * 100, 90.0) is None


def test_los_blancos_de_los_bordes_no_cuentan_para_el_minimo():
    assert "solo 99 caracteres" in _mensaje("  \n" + "a" * 99 + "\n  ", 90.0)


def test_texto_que_parece_ruido_se_rechaza():
    ruido = "|.,~_-" * 20  # 120 caracteres, ninguno alfanumérico
    esperado = "El texto del OCR parece ruido: solo el 0,0 % de sus caracteres son letras o dígitos (mínimo 50 %)."

    assert _mensaje(ruido, 90.0) == esperado


def test_proporcion_alfanumerica_justo_en_el_minimo_se_acepta():
    assert _validar_resultado("a" * 50 + "." * 50, 90.0) is None  # 50 de 100 = 0,5


def test_proporcion_alfanumerica_justo_por_debajo_del_minimo_se_rechaza():
    esperado = "El texto del OCR parece ruido: solo el 49,0 % de sus caracteres son letras o dígitos (mínimo 50 %)."

    assert _mensaje("a" * 49 + "." * 51, 90.0) == esperado  # 49 de 100 = 0,49


def test_los_blancos_no_cuentan_en_la_proporcion_alfanumerica():
    texto = "a" * 60 + " " * 200 + "b" * 40  # 100 caracteres alfanuméricos separados por muchos blancos

    assert _validar_resultado(texto, 90.0) is None


def test_las_letras_con_tilde_y_la_enie_cuentan_como_alfanumericas():
    assert _validar_resultado("ñáéíóú" * 20, 90.0) is None


def test_confianza_justo_en_el_minimo_se_acepta():
    assert _validar_resultado(TEXTO_FACTURA, 60.0) is None


def test_confianza_justo_por_debajo_del_minimo_se_rechaza():
    assert _mensaje(TEXTO_FACTURA, 59.9) == "El OCR tiene una confianza media de 59,9 (mínima 60)."


def test_confianza_baja_informa_la_cifra_y_el_minimo():
    assert _mensaje(TEXTO_FACTURA, 53.3) == "El OCR tiene una confianza media de 53,3 (mínima 60)."


def test_informa_solo_el_primer_criterio_que_falla():
    # "." * 10 incumple caracteres, proporción y confianza: se informa solo el de caracteres.
    mensaje = _mensaje("." * 10, 10.0)
    assert "solo 10 caracteres" in mensaje
    assert "ruido" not in mensaje and "confianza" not in mensaje

    # "." * 150 pasa el mínimo de caracteres pero es ruido y además tiene baja confianza: se informa el ruido.
    mensaje = _mensaje("." * 150, 10.0)
    assert "parece ruido" in mensaje
    assert "confianza" not in mensaje


@pytest.mark.parametrize(
    ("texto", "confianza"),
    [
        ("TOKENPRIVADO", 90.0),  # rechazado por corto
        ("TOKENPRIVADO" + "|" * 200, 90.0),  # rechazado por ruido
        ("TOKENPRIVADO " * 20, 10.0),  # rechazado por confianza baja
    ],
)
def test_el_mensaje_nunca_incluye_el_texto_reconocido(texto, confianza):
    assert "TOKENPRIVADO" not in _mensaje(texto, confianza)


def test_la_excepcion_es_de_dominio_y_conserva_el_mensaje():
    with pytest.raises(FacturaDistribuidoraIlegibleError) as error:
        _validar_resultado("", 90.0)

    assert error.value.mensaje == str(error.value)


def test_los_umbrales_son_configurables():
    assert _validar_resultado("a" * 10, 90.0, min_caracteres=10) is None
    assert "solo 10 caracteres (mínimo 11)" in _mensaje("a" * 10, 90.0, min_caracteres=11)
    assert "mínimo 90 %" in _mensaje("a" * 80 + "." * 20, 90.0, min_proporcion_alfanumerica=0.9)
    assert "mínima 80" in _mensaje(TEXTO_FACTURA, 70.0, confianza_minima=80)


@pytest.mark.parametrize(
    ("parametro", "valor"),
    [
        ("min_caracteres", 0),
        ("min_caracteres", -1),
        ("min_proporcion_alfanumerica", 0),
        ("min_proporcion_alfanumerica", -0.1),
        ("min_proporcion_alfanumerica", 1.1),
        ("min_proporcion_alfanumerica", float("nan")),
        ("confianza_minima", -1),
        ("confianza_minima", 100.1),
        ("confianza_minima", float("nan")),
    ],
)
def test_umbral_fuera_de_rango_es_un_error_de_uso(parametro, valor):
    with pytest.raises(ValueError, match=parametro):
        _validar_resultado(TEXTO_FACTURA, 90.0, **{parametro: valor})


@pytest.mark.parametrize("confianza", [-0.1, 100.1, float("nan"), float("inf")])
def test_confianza_media_fuera_de_rango_es_un_error_de_uso(confianza):
    with pytest.raises(ValueError, match="confianza_media"):
        _validar_resultado(TEXTO_FACTURA, confianza)


def test_los_extremos_de_los_rangos_son_validos():
    assert _validar_resultado(TEXTO_FACTURA, 100.0) is None
    assert _validar_resultado(TEXTO_FACTURA, 0.0, confianza_minima=0) is None
    assert _validar_resultado("a" * 100, 90.0, min_proporcion_alfanumerica=1) is None
    assert _validar_resultado("a", 90.0, min_caracteres=1) is None


def test_los_parametros_se_validan_antes_que_el_texto():
    with pytest.raises(ValueError, match="min_caracteres"):
        _validar_resultado("", 90.0, min_caracteres=0)  # con texto vacío, igual es un error de uso


@pytest.mark.parametrize(
    ("confianza", "mostrada"),
    [(59.96, "59,9"), (59.99, "59,9"), (59.9, "59,9"), (50, "50,0"), (0.0, "0,0")],
)
def test_la_confianza_se_trunca_y_nunca_se_muestra_igual_al_minimo(confianza, mostrada):
    # 59,96 redondeado a un decimal sería 60,0: igual al mínimo, pero está por debajo. Se trunca a 59,9.
    assert _mensaje(TEXTO_FACTURA, confianza) == f"El OCR tiene una confianza media de {mostrada} (mínima 60)."


@pytest.mark.parametrize(
    ("alfanumericos", "total", "mostrada"),
    [(4996, 10000, "49,9"), (4999, 10000, "49,9"), (499, 1000, "49,9"), (49, 100, "49,0")],
)
def test_la_proporcion_se_trunca_y_nunca_se_muestra_igual_al_minimo(alfanumericos, total, mostrada):
    # 49,96 % redondeado a un decimal sería 50,0 %: igual al mínimo, pero está por debajo. Se trunca a 49,9 %.
    texto = "a" * alfanumericos + "." * (total - alfanumericos)
    esperado = (
        f"El texto del OCR parece ruido: solo el {mostrada} % de sus caracteres son letras o dígitos (mínimo 50 %)."
    )

    assert _mensaje(texto, 90.0) == esperado


def test_los_minimos_con_decimales_se_muestran_con_coma():
    assert "(mínimo 75,5 %)" in _mensaje("a" * 75 + "." * 25, 90.0, min_proporcion_alfanumerica=0.755)
    assert "(mínima 59,5)" in _mensaje(TEXTO_FACTURA, 59.0, confianza_minima=59.5)


# --- Confianza de las palabras --------------------------------------------------------------------------------


def test_la_confianza_solo_cuenta_las_filas_con_palabras():
    datos = _datos(("", 1, 0, 0, -1), ("Cliente:", 1, 1, 1, 90), ("  ", 1, 1, 1, 50), ("123", 1, 1, 1, 80.5))

    assert _confianzas_de_palabras(datos) == [90.0, 80.5]


def test_una_palabra_con_confianza_negativa_no_cuenta():
    assert _confianzas_de_palabras(_datos(("raro", 1, 1, 1, -1))) == []


def test_la_confianza_con_columnas_de_distinto_largo_lanza_value_error():
    with pytest.raises(ValueError):
        _confianzas_de_palabras({"text": ["a", "b"], "conf": [90]})


# --- extraer_texto_ocr (con Tesseract simulado) ---------------------------------------------------------------

LINEA_LARGA = "Factura de energia electrica periodo octubre cliente 12345678 distribuidora zona norte medidor trifasico"
PALABRAS = len(LINEA_LARGA.split())
assert len(LINEA_LARGA) >= MIN_CARACTERES_OCR  # sola alcanza el mínimo de caracteres


def _pagina(*lineas, conf=90):
    """Arma la salida de `image_to_data` de una página: una fila estructural y las palabras de cada línea."""
    filas = [("", 1, 0, 0, -1)]
    for numero, linea in enumerate(lineas, start=1):
        filas += [(palabra, 1, 1, numero, conf) for palabra in linea.split()]
    return _datos(*filas)


class TesseractFalso:
    """Reemplaza `pytesseract.image_to_data`: devuelve un resultado por llamada y registra cómo se la llamó."""

    def __init__(self, *resultados):
        self.resultados = list(resultados)
        self.llamadas = []

    def __call__(self, imagen, **kwargs):
        self.llamadas.append((imagen, kwargs))
        resultado = self.resultados.pop(0)
        if isinstance(resultado, BaseException):  # incluye SystemExit, que pytesseract puede lanzar
            raise resultado
        return resultado


@pytest.fixture
def imagen():
    return Image.new("L", (20, 20), 255)


@pytest.fixture
def verificaciones(monkeypatch):
    """Simula `verificar_tesseract` (que ya tiene sus propios tests) y registra los idiomas verificados."""
    idiomas = []
    monkeypatch.setattr(extractor, "verificar_tesseract", idiomas.append)
    return idiomas


def _tesseract(monkeypatch, *resultados):
    falso = TesseractFalso(*resultados)
    monkeypatch.setattr(extractor.pytesseract, "image_to_data", falso)
    return falso


def test_los_tiempos_por_defecto_son_los_aprobados_y_provisionales():
    assert (TIMEOUT_PAGINA_S, TIMEOUT_TOTAL_S) == (30, 60)


def test_devuelve_el_texto_reconocido_una_linea_por_renglon(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, "Total a pagar 1500"))

    assert extraer_texto_ocr([imagen]) == f"{LINEA_LARGA}\nTotal a pagar 1500"


def test_ejecuta_tesseract_con_el_idioma_la_salida_en_diccionario_y_un_tope_de_tiempo(
    monkeypatch, verificaciones, imagen
):
    falso = _tesseract(monkeypatch, _pagina(LINEA_LARGA, LINEA_LARGA))

    extraer_texto_ocr([imagen])

    ((imagen_enviada, kwargs),) = falso.llamadas
    assert imagen_enviada is imagen
    assert kwargs["lang"] == "spa"
    assert kwargs["output_type"] == extractor.pytesseract.Output.DICT
    assert 0 < kwargs["timeout"] <= TIMEOUT_PAGINA_S


def test_verifica_tesseract_con_el_idioma_pedido_antes_de_reconocer(monkeypatch, imagen):
    orden = []
    monkeypatch.setattr(extractor, "verificar_tesseract", lambda idioma: orden.append(("verificar", idioma)))
    datos = _pagina(LINEA_LARGA, LINEA_LARGA)

    def image_to_data(_imagen, **kwargs):
        orden.append(("ocr", kwargs["lang"]))
        return datos

    monkeypatch.setattr(extractor.pytesseract, "image_to_data", image_to_data)

    extraer_texto_ocr([imagen], idioma="spa+eng")

    assert orden == [("verificar", "spa+eng"), ("ocr", "spa+eng")]


def test_si_tesseract_no_esta_disponible_no_intenta_el_ocr(monkeypatch, imagen):
    def verificar_que_falla(idioma):
        raise OcrNoDisponibleError("Falta el idioma 'spa' de Tesseract.")

    monkeypatch.setattr(extractor, "verificar_tesseract", verificar_que_falla)
    falso = _tesseract(monkeypatch)

    with pytest.raises(OcrNoDisponibleError, match="Falta el idioma"):
        extraer_texto_ocr([imagen])

    assert falso.llamadas == []


def test_junta_las_paginas_en_orden(monkeypatch, verificaciones, imagen):
    segunda = "Detalle de consumo por tramo horario valle pico resto"
    _tesseract(monkeypatch, _pagina(LINEA_LARGA), _pagina(segunda))

    assert extraer_texto_ocr([imagen, imagen]) == f"{LINEA_LARGA}\n{segunda}"


def test_la_confianza_es_el_promedio_de_todas_las_palabras_de_todas_las_paginas(monkeypatch, verificaciones, imagen):
    # Página 1 y 2: las mismas palabras, una al 50 y otra al 70. Promedio por palabra: 60, justo en el mínimo.
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, conf=50), _pagina(LINEA_LARGA, conf=70))

    assert extraer_texto_ocr([imagen, imagen]).count("\n") == 1


def test_el_promedio_pondera_por_palabra_y_no_por_pagina(monkeypatch, verificaciones, imagen):
    # Página 1: todas las palabras al 100. Página 2: 1 palabra al 0. Por página el promedio sería 50 (se rechazaría).
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, conf=100), _pagina("x", conf=0))

    assert extraer_texto_ocr([imagen, imagen]).endswith("\nx")


def test_las_filas_estructurales_no_bajan_la_confianza(monkeypatch, verificaciones, imagen):
    # `_pagina` ya incluye una fila estructural (texto vacío, conf -1): si contara, el promedio bajaría de 60.
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, conf=61))

    assert extraer_texto_ocr([imagen]) == LINEA_LARGA


def test_un_texto_con_baja_confianza_se_rechaza_como_ilegible(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, LINEA_LARGA, conf=40))

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="confianza media de 40,0"):
        extraer_texto_ocr([imagen])


def test_un_texto_demasiado_corto_se_rechaza_como_ilegible(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, _pagina("Hola mundo"))

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="solo 10 caracteres"):
        extraer_texto_ocr([imagen])


def test_una_pagina_sin_palabras_se_rechaza_como_sin_texto(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, _pagina())

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="no reconoció texto"):
        extraer_texto_ocr([imagen])


def test_un_fallo_de_tesseract_se_informa_con_el_codigo_de_salida_sin_su_detalle(monkeypatch, verificaciones, imagen):
    error = extractor.pytesseract.TesseractError(1, "DETALLE-PRIVADO con la ruta /tmp/tess_abc")
    _tesseract(monkeypatch, error)

    with pytest.raises(OcrNoDisponibleError) as capturado:
        extraer_texto_ocr([imagen])

    assert capturado.value.mensaje == "Tesseract falló al procesar la página 1 (código de salida 1)."
    assert capturado.value.__cause__ is error


def test_el_timeout_de_pytesseract_se_traduce_a_tiempo_excedido(monkeypatch, verificaciones, imagen):
    causa = RuntimeError("Tesseract process timeout")
    _tesseract(monkeypatch, causa)

    with pytest.raises(OcrTiempoExcedidoError) as capturado:
        extraer_texto_ocr([imagen], timeout_pagina_s=5)

    assert capturado.value.mensaje == "El OCR de la página 1 superó el tiempo máximo de 5 s."
    assert capturado.value.__cause__ is causa


def test_otro_runtime_error_no_se_disfraza_de_timeout(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, RuntimeError("algo inesperado"))

    with pytest.raises(RuntimeError, match="algo inesperado") as capturado:
        extraer_texto_ocr([imagen])

    assert not isinstance(capturado.value, OcrTiempoExcedidoError)


def test_tesseract_no_encontrado_por_pytesseract_se_informa_como_no_disponible(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, extractor.pytesseract.TesseractNotFoundError())

    with pytest.raises(OcrNoDisponibleError, match="error del sistema: TesseractNotFoundError") as capturado:
        extraer_texto_ocr([imagen])

    assert "PATH" not in capturado.value.mensaje  # no se copia el mensaje de pytesseract


def test_un_error_del_sistema_se_informa_sin_rutas(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, PermissionError(13, "Permission denied", "/tmp/tess_privado.png"))

    with pytest.raises(OcrNoDisponibleError) as capturado:
        extraer_texto_ocr([imagen])

    assert capturado.value.mensaje == "No se pudo ejecutar Tesseract (error del sistema: PermissionError)."


def test_el_fallo_se_informa_con_el_numero_de_pagina(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, _pagina(LINEA_LARGA), extractor.pytesseract.TesseractError(2, "x"))

    with pytest.raises(OcrNoDisponibleError, match="página 2"):
        extraer_texto_ocr([imagen, imagen])


def _reloj(monkeypatch, *instantes):
    """Reemplaza el reloj del extractor: cada lectura devuelve el siguiente instante."""
    lecturas = iter(instantes)
    monkeypatch.setattr(extractor, "time", SimpleNamespace(monotonic=lambda: next(lecturas)))


def test_cada_pagina_recibe_el_menor_entre_su_tope_y_lo_que_queda_del_total(monkeypatch, verificaciones, imagen):
    # Lecturas: inicio=0; antes de la pág. 1 → 0 (quedan 50); antes de la pág. 2 → 40 (quedan 10); fin → 41.
    _reloj(monkeypatch, 0, 0, 40, 41)
    falso = _tesseract(monkeypatch, _pagina(LINEA_LARGA), _pagina(LINEA_LARGA))

    extraer_texto_ocr([imagen, imagen], timeout_pagina_s=30, timeout_total_s=50)

    assert [kwargs["timeout"] for _, kwargs in falso.llamadas] == [30, 10]


def test_si_se_agota_el_tiempo_total_no_procesa_mas_paginas(monkeypatch, verificaciones, imagen):
    _reloj(monkeypatch, 0, 0, 60)  # al llegar a la página 2 ya pasaron los 60 s del total
    falso = _tesseract(monkeypatch, _pagina(LINEA_LARGA))

    with pytest.raises(OcrTiempoExcedidoError, match="tiempo total máximo de 60 s antes de procesar la página 2"):
        extraer_texto_ocr([imagen, imagen], timeout_total_s=60)

    assert len(falso.llamadas) == 1


def test_si_rige_el_tope_de_pagina_el_mensaje_informa_ese_tope(monkeypatch, verificaciones, imagen):
    # Página 2 empieza a los 20 s: quedan 40 s del total, más que el tope de 5 s, así que rige el de la página.
    _reloj(monkeypatch, 0, 0, 20)
    falso = _tesseract(monkeypatch, _pagina(LINEA_LARGA), RuntimeError("Tesseract process timeout"))

    with pytest.raises(OcrTiempoExcedidoError) as capturado:
        extraer_texto_ocr([imagen, imagen], timeout_pagina_s=5, timeout_total_s=60)

    assert capturado.value.mensaje == "El OCR de la página 2 superó el tiempo máximo de 5 s."
    assert falso.llamadas[1][1]["timeout"] == 5


def test_si_rige_el_total_el_mensaje_informa_el_total_y_no_el_tiempo_restante(monkeypatch, verificaciones, imagen):
    # Página 2 empieza a los 40 s: quedan 10 s del total, menos que el tope de 30 s, así que rige el total.
    _reloj(monkeypatch, 0, 0, 40)
    falso = _tesseract(monkeypatch, _pagina(LINEA_LARGA), RuntimeError("Tesseract process timeout"))

    with pytest.raises(OcrTiempoExcedidoError) as capturado:
        extraer_texto_ocr([imagen, imagen], timeout_pagina_s=30, timeout_total_s=50)

    assert capturado.value.mensaje == "El OCR superó el tiempo total máximo de 50 s en la página 2."
    assert falso.llamadas[1][1]["timeout"] == 10  # a Tesseract sí se le da lo que queda...
    assert "10" not in capturado.value.mensaje  # ...pero ese valor calculado no se muestra


def test_con_un_restante_fraccionario_el_mensaje_sigue_informando_el_limite_configurado(
    monkeypatch, verificaciones, imagen
):
    _reloj(monkeypatch, 0, 0, 0.4)
    _tesseract(monkeypatch, _pagina(LINEA_LARGA), RuntimeError("Tesseract process timeout"))

    with pytest.raises(OcrTiempoExcedidoError) as capturado:
        extraer_texto_ocr([imagen, imagen], timeout_total_s=0.7)

    assert capturado.value.mensaje == "El OCR superó el tiempo total máximo de 0.7 s en la página 2."


def test_cuando_lo_que_queda_del_total_es_igual_al_tope_de_pagina_rige_el_tope(monkeypatch, verificaciones, imagen):
    _reloj(monkeypatch, 0, 0, 30)  # quedan exactamente 30 s: no es menos que el tope de la página
    _tesseract(monkeypatch, _pagina(LINEA_LARGA), RuntimeError("Tesseract process timeout"))

    with pytest.raises(OcrTiempoExcedidoError, match="página 2 superó el tiempo máximo de 30 s"):
        extraer_texto_ocr([imagen, imagen], timeout_pagina_s=30, timeout_total_s=60)


def test_un_system_exit_de_pytesseract_se_traduce_a_no_disponible(monkeypatch, verificaciones, imagen):
    # `image_to_data` hace `raise SystemExit` cuando no entiende la versión de Tesseract.
    causa = SystemExit('Invalid tesseract version: "tesseract 0.1\\n"')
    _tesseract(monkeypatch, causa)

    with pytest.raises(OcrNoDisponibleError) as capturado:
        extraer_texto_ocr([imagen])

    assert capturado.value.mensaje == "Tesseract devolvió una versión no soportada o ilegible."
    assert "0.1" not in capturado.value.mensaje  # no se copia la versión
    assert capturado.value.__cause__ is causa


def test_una_pagina_en_blanco_en_el_medio_no_corta_el_proceso_ni_deja_lineas_vacias(
    monkeypatch, verificaciones, imagen
):
    primera = LINEA_LARGA
    ultima = "Detalle de consumo por tramo horario valle pico resto"
    falso = _tesseract(monkeypatch, _pagina(primera), _pagina(), _pagina(ultima))

    texto = extraer_texto_ocr([imagen, imagen, imagen])

    assert len(falso.llamadas) == 3  # procesó también la página que sigue a la blanca
    assert texto == f"{primera}\n{ultima}"
    assert all(linea.strip() for linea in texto.split("\n"))  # sin líneas vacías


def test_no_hay_paginas_es_un_error_de_uso(verificaciones):
    with pytest.raises(ValueError, match="paginas"):
        extraer_texto_ocr([])


@pytest.mark.parametrize("parametro", ["timeout_pagina_s", "timeout_total_s"])
@pytest.mark.parametrize("valor", [0, -1, float("nan"), float("inf")])
def test_un_tiempo_invalido_es_un_error_de_uso(parametro, valor, imagen, verificaciones):
    with pytest.raises(ValueError, match=parametro):
        extraer_texto_ocr([imagen], **{parametro: valor})


def test_los_errores_de_uso_se_detectan_antes_de_verificar_tesseract(monkeypatch, imagen):
    llamadas = []
    monkeypatch.setattr(extractor, "verificar_tesseract", llamadas.append)

    with pytest.raises(ValueError):
        extraer_texto_ocr([imagen], timeout_total_s=0)

    assert llamadas == []


def test_registra_solo_metricas_y_nunca_el_texto(monkeypatch, verificaciones, imagen, caplog):
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, "Total a pagar 1500", conf=88))

    with caplog.at_level(logging.INFO, logger=extractor.logger.name):
        texto = extraer_texto_ocr([imagen])

    mensaje = caplog.records[-1].getMessage()
    assert "paginas=1" in mensaje and f"palabras={PALABRAS + 4}" in mensaje and "confianza_media=88.0" in mensaje
    assert f"caracteres={len(texto)}" in mensaje
    assert "Factura" not in mensaje and "1500" not in mensaje


def test_los_mensajes_de_error_no_incluyen_el_texto_reconocido(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, _pagina("Cliente 12345678 deuda", conf=20))

    with pytest.raises(FacturaDistribuidoraIlegibleError) as capturado:
        extraer_texto_ocr([imagen])

    assert "12345678" not in capturado.value.mensaje


# --- reconocer_texto_ocr: el texto y la confianza media (Step 6.3) --------------------------------------------


def test_el_umbral_de_confianza_sigue_siendo_60():
    assert CONFIANZA_MINIMA_OCR == 60


def test_reconocer_texto_ocr_devuelve_el_texto_y_la_confianza_media(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, "Total a pagar 1500", conf=90))

    resultado = reconocer_texto_ocr([imagen])

    assert resultado == ResultadoOcr(texto=f"{LINEA_LARGA}\nTotal a pagar 1500", confianza_media=90.0)


def test_el_texto_de_reconocer_texto_ocr_es_exactamente_el_que_devuelve_extraer_texto_ocr(
    monkeypatch, verificaciones, imagen
):
    datos = _pagina(LINEA_LARGA, "Total a pagar 1500", conf=77)
    _tesseract(monkeypatch, datos, datos)

    detallado = reconocer_texto_ocr([imagen])
    simple = extraer_texto_ocr([imagen])

    assert isinstance(simple, str)
    assert simple == detallado.texto


def test_la_confianza_media_es_el_promedio_por_palabra_de_todas_las_paginas(monkeypatch, verificaciones, imagen):
    # Página 1: todas las palabras al 100. Página 2: 1 palabra al 0. El promedio es por palabra, no por página.
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, conf=100), _pagina("x", conf=0))

    resultado = reconocer_texto_ocr([imagen, imagen])

    assert resultado.confianza_media == pytest.approx(PALABRAS * 100 / (PALABRAS + 1))


def test_la_confianza_media_con_palabras_de_distinta_confianza_es_su_promedio(monkeypatch, verificaciones, imagen):
    palabras = LINEA_LARGA.split()
    confianzas = [100 if i % 2 == 0 else 70 for i in range(len(palabras))]
    datos = _datos(("", 1, 0, 0, -1), *[(p, 1, 1, 1, c) for p, c in zip(palabras, confianzas, strict=True)])
    _tesseract(monkeypatch, datos)

    resultado = reconocer_texto_ocr([imagen])

    assert resultado.confianza_media == pytest.approx(sum(confianzas) / len(confianzas))
    assert resultado.texto == LINEA_LARGA


def test_las_filas_estructurales_no_cuentan_en_la_confianza_media_devuelta(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, conf=61))

    assert reconocer_texto_ocr([imagen]).confianza_media == 61.0


@pytest.mark.parametrize("confianza", [60, 75, 100])
def test_una_confianza_dentro_del_rango_aceptado_se_devuelve_tal_cual(monkeypatch, verificaciones, imagen, confianza):
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, conf=confianza))

    resultado = reconocer_texto_ocr([imagen])

    assert resultado.confianza_media == float(confianza)
    assert CONFIANZA_MINIMA_OCR <= resultado.confianza_media <= 100


def test_una_confianza_menor_a_60_se_sigue_rechazando_con_la_funcion_detallada(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, conf=59))

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="confianza media de 59,0"):
        reconocer_texto_ocr([imagen])


def test_una_confianza_menor_a_60_se_sigue_rechazando_con_la_funcion_que_devuelve_str(
    monkeypatch, verificaciones, imagen
):
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, conf=59))

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="confianza media de 59,0"):
        extraer_texto_ocr([imagen])


def test_reconocer_texto_ocr_conserva_los_errores_de_uso_y_de_tesseract(monkeypatch, verificaciones, imagen):
    with pytest.raises(ValueError, match="paginas no puede estar vacío"):
        reconocer_texto_ocr([])
    with pytest.raises(ValueError, match="timeout_pagina_s"):
        reconocer_texto_ocr([imagen], timeout_pagina_s=0)
    _tesseract(monkeypatch, RuntimeError("Tesseract process timeout"))
    with pytest.raises(OcrTiempoExcedidoError):
        reconocer_texto_ocr([imagen])


def test_el_resultado_es_inmutable():
    resultado = ResultadoOcr(texto="x", confianza_media=70.0)

    with pytest.raises(AttributeError):
        setattr(resultado, "confianza_media", 99.0)  # noqa: B010 - se prueba justamente que no se puede asignar


def test_reconocer_texto_ocr_registra_la_confianza_pero_no_el_texto(monkeypatch, verificaciones, imagen, caplog):
    _tesseract(monkeypatch, _pagina(LINEA_LARGA, "Cliente 12345678 deuda", conf=88))

    with caplog.at_level(logging.INFO, logger=extractor.__name__):
        reconocer_texto_ocr([imagen])

    mensaje = caplog.records[-1].getMessage()
    assert "confianza_media=88.0" in mensaje
    assert "12345678" not in mensaje and "Factura" not in mensaje
