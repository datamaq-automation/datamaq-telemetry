"""tests/unit/test_localizador_regiones.py — Localización de la región vecina a la etiqueta de un campo.

Usa palabras y cajas ARTIFICIALES: no ejecuta Tesseract ni abre imágenes. Todas las cuentas salen a mano.
"""

from dataclasses import FrozenInstanceError

import pytest

from src.infrastructure.ocr.localizador_regiones import (
    Caja,
    ConfiguracionCampo,
    Direccion,
    EstadoLocalizacion,
    Ocurrencia,
    localizar_region,
    localizar_regiones,
)
from src.infrastructure.ocr.palabras_ocr import PalabraOcr

IMAGEN = (1000, 800)  # (ancho, alto)


def _palabra(texto, izquierda, arriba, ancho=60, alto=20, linea=1, confianza=95.0, bloque=1, parrafo=1):
    return PalabraOcr(texto, izquierda, arriba, ancho, alto, confianza, bloque, parrafo, linea)


def _campo(etiquetas=("total",), direccion=Direccion.DERECHA, **opciones):
    opciones.setdefault("largo_en_alturas", 10)
    return ConfiguracionCampo("total", etiquetas, direccion, **opciones)


# --- Etiqueta encontrada y cálculo de la región ------------------------------------------------------------------


def test_encuentra_la_etiqueta_y_calcula_la_region_a_la_derecha():
    # Etiqueta: x 100..160, y 200..220 (alto 20). Separación 0,5 -> 10 px; largo 10 -> 200 px; margen 0,3 -> 6 px.
    palabras = [_palabra("Total", 100, 200)]

    resultado = localizar_region(palabras, _campo(), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA
    assert resultado.region is not None
    assert resultado.region.etiqueta == Caja(100, 200, 160, 220)
    assert resultado.region.region == Caja(170, 194, 370, 226)


def test_calcula_la_region_debajo_de_la_etiqueta():
    # y: desde 220 + 10 hasta 230 + largo (3 alturas = 60); x: de 100 - 6 a 160 + 6.
    palabras = [_palabra("Total", 100, 200)]

    resultado = localizar_region(palabras, _campo(direccion=Direccion.DEBAJO, largo_en_alturas=3), IMAGEN)

    assert resultado.region is not None
    assert resultado.region.region == Caja(94, 230, 166, 290)


def test_la_region_resultante_lleva_el_nombre_del_campo():
    resultado = localizar_region([_palabra("Total", 100, 200)], _campo(), IMAGEN)

    assert resultado.campo == "total"
    assert resultado.region is not None
    assert resultado.region.campo == "total"


def test_una_etiqueta_de_varias_palabras_une_sus_cajas():
    palabras = [
        _palabra("Total", 100, 200, ancho=50),
        _palabra("a", 160, 202, ancho=10, alto=16),
        _palabra("pagar", 180, 198, ancho=55, alto=24),
    ]

    resultado = localizar_region(palabras, _campo(etiquetas=("total a pagar",)), IMAGEN)

    assert resultado.region is not None
    assert resultado.region.etiqueta == Caja(100, 198, 235, 222)  # unión de las tres cajas


@pytest.mark.parametrize(
    "texto",
    ["TOTAL", "total", "Total:", "TÓTAL", "(Total)"],
    ids=["mayusculas", "minusculas", "con_dos_puntos", "con_tilde", "con_parentesis"],
)
def test_la_comparacion_ignora_mayusculas_tildes_y_signos(texto):
    resultado = localizar_region([_palabra(texto, 100, 200)], _campo(), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA


def test_la_etiqueta_se_puede_escribir_con_tildes_y_signos():
    resultado = localizar_region([_palabra("emision", 100, 200)], _campo(etiquetas=("Emisión:",)), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA


def test_acepta_etiquetas_alternativas():
    campo = _campo(etiquetas=("total a pagar", "importe total"))
    palabras = [_palabra("Importe", 100, 200), _palabra("total", 170, 200)]

    assert localizar_region(palabras, campo, IMAGEN).estado is EstadoLocalizacion.ENCONTRADA


def test_las_palabras_de_la_etiqueta_deben_ser_consecutivas_y_estar_en_orden():
    campo = _campo(etiquetas=("total a pagar",))
    salteada = [
        _palabra("Total", 100, 200),
        _palabra("neto", 170, 200),
        _palabra("a", 230, 200),
        _palabra("pagar", 260, 200),
    ]
    desordenada = [_palabra("pagar", 100, 200), _palabra("a", 170, 200), _palabra("total", 200, 200)]

    assert localizar_region(salteada, campo, IMAGEN).estado is EstadoLocalizacion.NO_ENCONTRADA
    assert localizar_region(desordenada, campo, IMAGEN).estado is EstadoLocalizacion.NO_ENCONTRADA


def test_las_palabras_de_la_etiqueta_deben_estar_en_la_misma_linea():
    campo = _campo(etiquetas=("total a pagar",))
    palabras = [
        _palabra("Total", 100, 200, linea=1),
        _palabra("a", 170, 240, linea=2),
        _palabra("pagar", 200, 240, linea=2),
    ]

    assert localizar_region(palabras, campo, IMAGEN).estado is EstadoLocalizacion.NO_ENCONTRADA


def test_una_palabra_que_solo_contiene_la_etiqueta_no_coincide():
    # "totales" no es "total": se compara palabra por palabra, no por subcadena.
    assert (
        localizar_region([_palabra("totales", 100, 200)], _campo(), IMAGEN).estado is EstadoLocalizacion.NO_ENCONTRADA
    )


def test_si_se_superponen_dos_variantes_de_la_etiqueta_gana_la_mas_larga():
    campo = _campo(etiquetas=("total", "total a pagar"), ocurrencia=Ocurrencia.UNICA)
    palabras = [_palabra("Total", 100, 200), _palabra("a", 170, 200, ancho=10), _palabra("pagar", 190, 200)]

    resultado = localizar_region(palabras, campo, IMAGEN)

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA  # no es ambigua: es una sola etiqueta
    assert resultado.region is not None
    assert resultado.region.etiqueta == Caja(100, 200, 250, 220)


def test_ignora_las_palabras_que_son_solo_signos():
    campo = _campo(etiquetas=("total a pagar",))
    palabras = [
        _palabra("Total", 100, 200),
        _palabra("-", 170, 200, ancho=8),
        _palabra("a", 190, 200, ancho=10),
        _palabra("pagar", 210, 200),
    ]

    assert localizar_region(palabras, campo, IMAGEN).estado is EstadoLocalizacion.ENCONTRADA


def test_ignora_las_palabras_con_confianza_menor_que_la_minima():
    campo = _campo(confianza_minima_etiqueta=60)

    assert (
        localizar_region([_palabra("Total", 100, 200, confianza=59.9)], campo, IMAGEN).estado
        is EstadoLocalizacion.NO_ENCONTRADA
    )
    assert (
        localizar_region([_palabra("Total", 100, 200, confianza=60.0)], campo, IMAGEN).estado
        is EstadoLocalizacion.ENCONTRADA
    )


# --- Palabras descartadas dentro de una etiqueta de varias palabras ----------------------------------------------
# Una palabra con caja inválida o poca confianza NO desaparece de la secuencia: si estuviera en medio de la etiqueta,
# esta no debe coincidir (de lo contrario "Total", una palabra descartada y "a pagar" se leerían como "total a pagar").

CAMPO_TOTAL_A_PAGAR = {"etiquetas": ("total a pagar",)}


def _etiqueta_con_intermedia(**intermedia):
    """ "Total [neto] a pagar" en una misma línea; `intermedia` modifica la palabra del medio."""
    datos = {"texto": "neto", "izquierda": 170, "arriba": 200, "ancho": 40, "alto": 20, "linea": 1, "confianza": 95.0}
    datos.update(intermedia)
    return [
        _palabra("Total", 100, 200),
        _palabra(
            datos["texto"],
            datos["izquierda"],
            datos["arriba"],
            datos["ancho"],
            datos["alto"],
            datos["linea"],
            datos["confianza"],
        ),
        _palabra("a", 230, 200, ancho=10),
        _palabra("pagar", 250, 200),
    ]


@pytest.mark.parametrize(
    "intermedia",
    [
        {"ancho": 0},
        {"alto": 0},
        {"ancho": -5},
        {"izquierda": -3},
        {"arriba": -3},
        {"izquierda": 1500},  # totalmente fuera de la imagen
    ],
    ids=["ancho_cero", "alto_cero", "ancho_negativo", "x_negativa", "y_negativa", "fuera_de_la_imagen"],
)
def test_una_palabra_intermedia_con_caja_invalida_no_permite_el_falso_match(intermedia):
    campo = _campo(**CAMPO_TOTAL_A_PAGAR)

    resultado = localizar_region(_etiqueta_con_intermedia(**intermedia), campo, IMAGEN)

    assert resultado.estado is EstadoLocalizacion.NO_ENCONTRADA


def test_una_palabra_intermedia_con_confianza_menor_que_la_minima_no_permite_el_falso_match():
    campo = _campo(**CAMPO_TOTAL_A_PAGAR, confianza_minima_etiqueta=60)

    resultado = localizar_region(_etiqueta_con_intermedia(confianza=20.0), campo, IMAGEN)

    assert resultado.estado is EstadoLocalizacion.NO_ENCONTRADA


def test_una_palabra_de_la_etiqueta_con_confianza_insuficiente_tampoco_coincide():
    campo = _campo(**CAMPO_TOTAL_A_PAGAR, confianza_minima_etiqueta=60)
    palabras = [
        _palabra("Total", 100, 200),
        _palabra("a", 170, 200, ancho=10, confianza=20.0),
        _palabra("pagar", 190, 200),
    ]

    assert localizar_region(palabras, campo, IMAGEN).estado is EstadoLocalizacion.NO_ENCONTRADA


def test_una_palabra_intermedia_distinta_y_valida_tampoco_coincide_control():
    campo = _campo(**CAMPO_TOTAL_A_PAGAR, confianza_minima_etiqueta=60)

    assert localizar_region(_etiqueta_con_intermedia(), campo, IMAGEN).estado is EstadoLocalizacion.NO_ENCONTRADA


def test_sin_la_palabra_intermedia_la_etiqueta_contigua_si_se_encuentra_control():
    campo = _campo(**CAMPO_TOTAL_A_PAGAR, confianza_minima_etiqueta=60)
    palabras = [_palabra("Total", 100, 200), _palabra("a", 170, 200, ancho=10), _palabra("pagar", 190, 200)]

    assert localizar_region(palabras, campo, IMAGEN).estado is EstadoLocalizacion.ENCONTRADA


def test_las_palabras_descartadas_fuera_de_la_etiqueta_no_impiden_encontrarla_control():
    campo = _campo(**CAMPO_TOTAL_A_PAGAR, confianza_minima_etiqueta=60)
    palabras = [
        _palabra("Cliente", 20, 200, ancho=0),  # caja inválida antes de la etiqueta
        _palabra("Total", 100, 200),
        _palabra("a", 170, 200, ancho=10),
        _palabra("pagar", 190, 200),
        _palabra("1500", 260, 200, confianza=10.0),  # confianza insuficiente después de la etiqueta
    ]

    resultado = localizar_region(palabras, campo, IMAGEN)

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA
    assert resultado.region is not None
    assert resultado.region.etiqueta == Caja(100, 200, 250, 220)  # solo las tres palabras de la etiqueta


def test_un_signo_suelto_con_caja_invalida_entre_las_palabras_de_la_etiqueta_se_sigue_ignorando():
    # Un guion no es una palabra de la etiqueta: se ignora aunque su caja sea inválida.
    campo = _campo(**CAMPO_TOTAL_A_PAGAR)
    palabras = [
        _palabra("Total", 100, 200),
        _palabra("-", 170, 200, ancho=0),
        _palabra("a", 190, 200, ancho=10),
        _palabra("pagar", 210, 200),
    ]

    assert localizar_region(palabras, campo, IMAGEN).estado is EstadoLocalizacion.ENCONTRADA


def test_una_palabra_con_caja_invalida_en_otra_linea_no_afecta_a_la_etiqueta_control():
    campo = _campo(**CAMPO_TOTAL_A_PAGAR)
    palabras = [
        _palabra("Total", 100, 200),
        _palabra("a", 170, 200, ancho=10),
        _palabra("pagar", 190, 200),
        _palabra("neto", 100, 300, linea=2, ancho=0),
    ]

    assert localizar_region(palabras, campo, IMAGEN).estado is EstadoLocalizacion.ENCONTRADA


# --- Etiqueta no encontrada, resultado vacío ---------------------------------------------------------------------


def test_sin_palabras_el_resultado_es_no_encontrada_y_vacio():
    resultado = localizar_region([], _campo(), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.NO_ENCONTRADA
    assert resultado.regiones == ()
    assert resultado.region is None


def test_si_la_etiqueta_no_esta_el_resultado_es_no_encontrada():
    palabras = [_palabra("Fecha", 100, 100), _palabra("Cliente", 100, 140)]

    resultado = localizar_region(palabras, _campo(), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.NO_ENCONTRADA
    assert resultado.region is None


# --- Etiqueta repetida -------------------------------------------------------------------------------------------


def _total_dos_veces():
    return [_palabra("Total", 100, 200), _palabra("Total", 100, 500, linea=2)]


def test_una_etiqueta_repetida_con_ocurrencia_unica_es_ambigua_y_no_elige():
    resultado = localizar_region(_total_dos_veces(), _campo(ocurrencia=Ocurrencia.UNICA), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.AMBIGUA
    assert resultado.region is None
    assert [r.etiqueta.arriba for r in resultado.regiones] == [200, 500]  # todas las candidatas, en orden de lectura


def test_la_ocurrencia_unica_es_el_comportamiento_por_defecto():
    assert localizar_region(_total_dos_veces(), _campo(), IMAGEN).estado is EstadoLocalizacion.AMBIGUA


def test_con_ocurrencia_primera_elige_la_primera_en_orden_de_lectura():
    resultado = localizar_region(_total_dos_veces(), _campo(ocurrencia=Ocurrencia.PRIMERA), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA
    assert resultado.region is not None
    assert resultado.region.etiqueta.arriba == 200
    assert len(resultado.regiones) == 1


def test_con_ocurrencia_ultima_elige_la_ultima_en_orden_de_lectura():
    resultado = localizar_region(_total_dos_veces(), _campo(ocurrencia=Ocurrencia.ULTIMA), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA
    assert resultado.region is not None
    assert resultado.region.etiqueta.arriba == 500


def test_el_orden_de_lectura_es_el_de_las_palabras_recibidas_no_el_de_las_coordenadas():
    palabras = [_palabra("Total", 100, 500, linea=2), _palabra("Total", 100, 200, linea=1)]

    resultado = localizar_region(palabras, _campo(ocurrencia=Ocurrencia.PRIMERA), IMAGEN)

    assert resultado.region is not None
    assert resultado.region.etiqueta.arriba == 500


# --- Etiqueta en distintas posiciones y tamaños de imagen --------------------------------------------------------


@pytest.mark.parametrize(
    ("izquierda", "arriba"),
    [(0, 0), (100, 200), (400, 50), (700, 700)],
    ids=["esquina", "izquierda", "arriba", "abajo"],
)
def test_la_region_acompana_a_la_etiqueta_donde_este(izquierda, arriba):
    resultado = localizar_region([_palabra("Total", izquierda, arriba)], _campo(largo_en_alturas=5), IMAGEN)

    assert resultado.region is not None
    region = resultado.region.region
    assert region.izquierda == izquierda + 60 + 10  # borde derecho de la etiqueta más la separación
    assert region.derecha == region.izquierda + 100  # largo: 5 alturas de 20 px
    assert region.arriba == max(0, arriba - 6)
    assert region.abajo == arriba + 20 + 6


def test_la_region_es_proporcional_a_la_altura_de_la_etiqueta():
    # La misma página al doble de resolución: todas las medidas, y por lo tanto la región, se duplican.
    simple = localizar_region([_palabra("Total", 100, 200, ancho=60, alto=20)], _campo(), (1000, 800))
    doble = localizar_region([_palabra("Total", 200, 400, ancho=120, alto=40)], _campo(), (2000, 1600))

    assert simple.region is not None
    assert doble.region is not None
    region = simple.region.region
    assert doble.region.region == Caja(region.izquierda * 2, region.arriba * 2, region.derecha * 2, region.abajo * 2)


@pytest.mark.parametrize("tamano", [(300, 200), (1000, 800), (4000, 6000)])
def test_funciona_con_imagenes_de_distintos_tamanos(tamano):
    resultado = localizar_region([_palabra("Total", 20, 20)], _campo(largo_en_alturas=5), tamano)

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA
    assert resultado.region is not None
    assert resultado.region.region == Caja(90, 14, 190, 46)


# --- Límites de la imagen ----------------------------------------------------------------------------------------


def test_la_region_se_recorta_a_los_limites_de_la_imagen():
    # Etiqueta cerca del borde derecho: la región de 200 px se queda en lo que cabe.
    resultado = localizar_region([_palabra("Total", 900, 200)], _campo(), IMAGEN)

    assert resultado.region is not None
    assert resultado.region.region == Caja(970, 194, 1000, 226)


def test_la_region_arriba_o_abajo_se_recorta_en_los_bordes():
    arriba = localizar_region([_palabra("Total", 100, 2)], _campo(), IMAGEN)
    abajo = localizar_region([_palabra("Total", 100, 785)], _campo(), IMAGEN)

    assert arriba.region is not None
    assert arriba.region.region.arriba == 0
    assert abajo.region is not None
    assert abajo.region.region.abajo == 800


def test_la_region_debajo_se_recorta_en_el_borde_inferior():
    resultado = localizar_region([_palabra("Total", 100, 760)], _campo(direccion=Direccion.DEBAJO), IMAGEN)

    assert resultado.region is not None
    assert resultado.region.region.abajo == 800


def test_si_la_region_queda_totalmente_fuera_de_la_imagen_el_resultado_lo_indica():
    # La etiqueta toca el borde derecho: la región empezaría en x = 1005, fuera de la imagen.
    resultado = localizar_region([_palabra("Total", 940, 200)], _campo(), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.FUERA_DE_LA_IMAGEN
    assert resultado.regiones == ()
    assert resultado.region is None


def test_una_region_debajo_totalmente_fuera_de_la_imagen_tambien_se_informa():
    resultado = localizar_region([_palabra("Total", 100, 790)], _campo(direccion=Direccion.DEBAJO), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.FUERA_DE_LA_IMAGEN


def test_una_candidata_fuera_de_la_imagen_no_vuelve_ambigua_a_la_otra():
    palabras = [_palabra("Total", 940, 200), _palabra("Total", 100, 500, linea=2)]

    resultado = localizar_region(palabras, _campo(), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA
    assert resultado.region is not None
    assert resultado.region.etiqueta.arriba == 500


def test_una_etiqueta_que_sobresale_de_la_imagen_se_recorta():
    resultado = localizar_region([_palabra("Total", 970, 200, ancho=60)], _campo(direccion=Direccion.DEBAJO), IMAGEN)

    assert resultado.region is not None
    assert resultado.region.etiqueta == Caja(970, 200, 1000, 220)  # recortada al ancho de la imagen
    assert resultado.region.region.derecha == 1000


# --- Cajas inválidas ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "caja",
    [
        {"ancho": 0},
        {"alto": 0},
        {"ancho": -10},
        {"alto": -10},
        {"izquierda": -5},
        {"arriba": -5},
        {"izquierda": 1200},  # totalmente a la derecha de la imagen
        {"arriba": 900},  # totalmente debajo de la imagen
    ],
    ids=[
        "ancho_cero",
        "alto_cero",
        "ancho_negativo",
        "alto_negativo",
        "x_negativa",
        "y_negativa",
        "fuera_x",
        "fuera_y",
    ],
)
def test_una_etiqueta_con_caja_invalida_se_ignora(caja):
    valores = {"izquierda": 100, "arriba": 200, "ancho": 60, "alto": 20} | caja
    palabra = PalabraOcr(
        "Total", valores["izquierda"], valores["arriba"], valores["ancho"], valores["alto"], 95.0, 1, 1, 1
    )

    resultado = localizar_region([palabra], _campo(), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.NO_ENCONTRADA


def test_una_caja_invalida_no_impide_encontrar_otra_etiqueta_valida():
    palabras = [_palabra("Total", 100, 200, ancho=0), _palabra("Total", 100, 500, linea=2)]

    resultado = localizar_region(palabras, _campo(), IMAGEN)

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA
    assert resultado.region is not None
    assert resultado.region.etiqueta.arriba == 500


# --- Varios campos y errores de uso ------------------------------------------------------------------------------


def test_localiza_varios_campos_y_los_devuelve_por_nombre():
    palabras = [_palabra("Factura", 100, 100), _palabra("Total", 100, 300, linea=2)]
    campos = [
        ConfiguracionCampo("numero", ("factura",), Direccion.DERECHA, largo_en_alturas=5),
        ConfiguracionCampo("total", ("total",), Direccion.DEBAJO, largo_en_alturas=2),
        ConfiguracionCampo("fecha", ("fecha",), Direccion.DERECHA, largo_en_alturas=5),
    ]

    resultados = localizar_regiones(palabras, campos, IMAGEN)

    assert list(resultados) == ["numero", "total", "fecha"]
    assert resultados["numero"].estado is EstadoLocalizacion.ENCONTRADA
    assert resultados["total"].estado is EstadoLocalizacion.ENCONTRADA
    assert resultados["fecha"].estado is EstadoLocalizacion.NO_ENCONTRADA


def test_no_se_aceptan_dos_campos_con_el_mismo_nombre():
    campo = ConfiguracionCampo("total", ("total",), Direccion.DERECHA, largo_en_alturas=5)

    with pytest.raises(ValueError, match="repetirse"):
        localizar_regiones([], [campo, campo], IMAGEN)


@pytest.mark.parametrize("tamano", [(0, 800), (1000, 0), (-1, 800), (1000, -5)])
def test_un_tamano_de_imagen_no_positivo_se_rechaza(tamano):
    with pytest.raises(ValueError, match="tamano_imagen"):
        localizar_region([_palabra("Total", 100, 200)], _campo(), tamano)


@pytest.mark.parametrize(
    "parametros",
    [
        {"nombre": " "},
        {"etiquetas": ()},
        {"etiquetas": ("",)},
        {"etiquetas": ("...",)},
        {"largo_en_alturas": 0},
        {"largo_en_alturas": -1},
        {"largo_en_alturas": float("inf")},
        {"largo_en_alturas": float("nan")},
        {"separacion_en_alturas": -0.1},
        {"margen_en_alturas": -0.1},
        {"confianza_minima_etiqueta": -1},
        {"confianza_minima_etiqueta": 101},
    ],
)
def test_una_configuracion_invalida_se_rechaza(parametros):
    base = {"nombre": "total", "etiquetas": ("total",), "direccion": Direccion.DERECHA, "largo_en_alturas": 5}

    with pytest.raises(ValueError):
        ConfiguracionCampo(**(base | parametros))


BASE_VALIDA = {"nombre": "total", "etiquetas": ("total",), "direccion": Direccion.DERECHA, "largo_en_alturas": 5}


@pytest.mark.parametrize(
    "etiquetas",
    ["total", "total a pagar", b"total"],
    ids=["texto_de_una_palabra", "texto_de_varias_palabras", "bytes"],
)
def test_las_etiquetas_como_un_unico_texto_se_rechazan(etiquetas):
    # Es el error típico de escribir ("total") en lugar de ("total",): leído como secuencia daría una etiqueta por letra.
    with pytest.raises(ValueError, match="etiquetas debe ser una tupla o lista"):
        ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": etiquetas}))


@pytest.mark.parametrize(
    "etiquetas", [None, 5, {"total"}, {"total": 1}], ids=["none", "numero", "conjunto", "diccionario"]
)
def test_las_etiquetas_que_no_son_tupla_ni_lista_se_rechazan(etiquetas):
    with pytest.raises(ValueError, match="etiquetas debe ser una tupla o lista"):
        ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": etiquetas}))


@pytest.mark.parametrize("etiquetas", [("total", 5), (None,), ("total", b"neto")], ids=["numero", "none", "bytes"])
def test_las_etiquetas_con_elementos_que_no_son_texto_se_rechazan(etiquetas):
    with pytest.raises(ValueError, match="deben ser textos"):
        ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": etiquetas}))


@pytest.mark.parametrize("direccion", ["derecha", "DERECHA", None, 1, Ocurrencia.UNICA], ids=repr)
def test_la_direccion_debe_ser_un_valor_de_direccion(direccion):
    with pytest.raises(ValueError, match="direccion debe ser un valor de Direccion"):
        ConfiguracionCampo(**(BASE_VALIDA | {"direccion": direccion}))


@pytest.mark.parametrize("ocurrencia", ["unica", "primera", None, 0, Direccion.DERECHA], ids=repr)
def test_la_ocurrencia_debe_ser_un_valor_de_ocurrencia(ocurrencia):
    with pytest.raises(ValueError, match="ocurrencia debe ser un valor de Ocurrencia"):
        ConfiguracionCampo(**(BASE_VALIDA | {"ocurrencia": ocurrencia}))


@pytest.mark.parametrize("nombre", [None, 5, b"total"], ids=["none", "numero", "bytes"])
def test_el_nombre_debe_ser_un_texto(nombre):
    with pytest.raises(ValueError, match="nombre debe ser un texto"):
        ConfiguracionCampo(**(BASE_VALIDA | {"nombre": nombre}))


@pytest.mark.parametrize(
    "parametro", ["largo_en_alturas", "separacion_en_alturas", "margen_en_alturas", "confianza_minima_etiqueta"]
)
@pytest.mark.parametrize("valor", ["5", None, True, [5]], ids=["texto", "none", "booleano", "lista"])
def test_los_parametros_numericos_deben_ser_numeros(parametro, valor):
    with pytest.raises(ValueError, match=f"{parametro} debe ser un número"):
        ConfiguracionCampo(**(BASE_VALIDA | {parametro: valor}))


def test_una_configuracion_valida_se_acepta_con_etiquetas_en_tupla_o_en_lista():
    en_tupla = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ("total a pagar", "importe total")}))
    en_lista = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["total a pagar", "importe total"]}))

    assert en_tupla.frases_normalizadas() == en_lista.frases_normalizadas()
    assert en_tupla.frases_normalizadas() == (("total", "a", "pagar"), ("importe", "total"))


@pytest.mark.parametrize("direccion", list(Direccion))
@pytest.mark.parametrize("ocurrencia", list(Ocurrencia))
def test_se_aceptan_todos_los_valores_de_los_enums(direccion, ocurrencia):
    campo = ConfiguracionCampo(**(BASE_VALIDA | {"direccion": direccion, "ocurrencia": ocurrencia}))

    assert (campo.direccion, campo.ocurrencia) == (direccion, ocurrencia)


def test_se_aceptan_numeros_enteros_y_decimales_y_los_valores_por_defecto():
    entero = ConfiguracionCampo(**(BASE_VALIDA | {"largo_en_alturas": 5, "separacion_en_alturas": 0}))
    decimal = ConfiguracionCampo(**(BASE_VALIDA | {"largo_en_alturas": 5.5, "confianza_minima_etiqueta": 60}))
    por_defecto = ConfiguracionCampo(**BASE_VALIDA)

    assert (entero.largo_en_alturas, entero.separacion_en_alturas) == (5, 0)
    assert (decimal.largo_en_alturas, decimal.confianza_minima_etiqueta) == (5.5, 60)
    assert (por_defecto.ocurrencia, por_defecto.separacion_en_alturas) == (Ocurrencia.UNICA, 0.5)


# --- Parámetros finitos pero enormes: no deben desbordar -----------------------------------------------------------
# Etiqueta: x 100..160, y 200..220 (alto 20); separación 0,5 -> 10 px; margen 0,3 -> 6 px; largo por defecto 10 -> 200 px.


@pytest.mark.parametrize(
    ("direccion", "parametros", "estado", "region"),
    [
        (Direccion.DERECHA, {"largo_en_alturas": 1e308}, EstadoLocalizacion.ENCONTRADA, Caja(170, 194, 1000, 226)),
        (Direccion.DEBAJO, {"largo_en_alturas": 1e308}, EstadoLocalizacion.ENCONTRADA, Caja(94, 230, 166, 800)),
        (Direccion.DERECHA, {"separacion_en_alturas": 1e308}, EstadoLocalizacion.FUERA_DE_LA_IMAGEN, None),
        (Direccion.DEBAJO, {"separacion_en_alturas": 1e308}, EstadoLocalizacion.FUERA_DE_LA_IMAGEN, None),
        (Direccion.DERECHA, {"margen_en_alturas": 1e308}, EstadoLocalizacion.ENCONTRADA, Caja(170, 0, 370, 800)),
        (Direccion.DEBAJO, {"margen_en_alturas": 1e308}, EstadoLocalizacion.ENCONTRADA, Caja(0, 230, 1000, 430)),
        (
            Direccion.DERECHA,
            {"largo_en_alturas": 1e308, "separacion_en_alturas": 1e308, "margen_en_alturas": 1e308},
            EstadoLocalizacion.FUERA_DE_LA_IMAGEN,
            None,
        ),
        (Direccion.DERECHA, {"largo_en_alturas": 10**30}, EstadoLocalizacion.ENCONTRADA, Caja(170, 194, 1000, 226)),
    ],
    ids=[
        "largo_derecha",
        "largo_debajo",
        "separacion_derecha",
        "separacion_debajo",
        "margen_derecha",
        "margen_debajo",
        "todo_enorme",
        "largo_entero_enorme",
    ],
)
def test_los_parametros_enormes_no_desbordan_y_la_region_respeta_la_imagen(direccion, parametros, estado, region):
    campo = _campo(direccion=direccion, **parametros)

    resultado = localizar_region([_palabra("Total", 100, 200)], campo, IMAGEN)  # no debe lanzar OverflowError

    assert resultado.estado is estado
    if region is None:
        assert resultado.regiones == ()
    else:
        assert resultado.region is not None
        assert resultado.region.region == region
        assert 0 <= region.izquierda < region.derecha <= IMAGEN[0]
        assert 0 <= region.arriba < region.abajo <= IMAGEN[1]


@pytest.mark.parametrize("parametro", ["largo_en_alturas", "separacion_en_alturas", "margen_en_alturas"])
def test_un_entero_demasiado_grande_para_un_float_se_rechaza_con_value_error(parametro):
    with pytest.raises(ValueError, match="finito"):
        ConfiguracionCampo(**(BASE_VALIDA | {parametro: 10**400}))


# --- Las etiquetas se guardan como tupla: configuración inmutable y hashable ---------------------------------------


def test_las_etiquetas_pasadas_como_lista_se_guardan_como_tupla():
    campo = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["total a pagar", "importe total"]}))

    assert isinstance(campo.etiquetas, tuple)
    assert campo.etiquetas == ("total a pagar", "importe total")


def test_las_etiquetas_pasadas_como_tupla_se_conservan():
    campo = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ("total a pagar", "importe total")}))

    assert campo.etiquetas == ("total a pagar", "importe total")


def test_modificar_la_lista_original_no_afecta_a_la_configuracion():
    originales = ["total"]
    campo = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": originales}))

    originales.append("")  # una etiqueta vacía, que la validación habría rechazado
    originales[0] = "otra cosa"

    assert campo.etiquetas == ("total",)
    assert campo.frases_normalizadas() == (("total",),)
    assert localizar_region([_palabra("Total", 100, 200)], campo, IMAGEN).estado is EstadoLocalizacion.ENCONTRADA


def test_no_se_puede_modificar_la_coleccion_de_etiquetas_de_una_configuracion():
    campo = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["total"]}))

    with pytest.raises(AttributeError):
        campo.etiquetas.append("otra")  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        campo.etiquetas[0] = "otra"  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        campo.etiquetas = ("otra",)  # type: ignore[misc]

    assert campo.etiquetas == ("total",)


def test_la_configuracion_es_hashable_aunque_se_haya_creado_con_una_lista():
    con_lista = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["total", "importe total"]}))
    con_tupla = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ("total", "importe total")}))

    assert hash(con_lista) == hash(con_tupla)
    assert con_lista == con_tupla
    assert {con_lista: "valor"}[con_tupla] == "valor"
    assert len({con_lista, con_tupla}) == 1


def test_dos_configuraciones_con_distintas_etiquetas_no_son_iguales():
    uno = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["total"]}))
    otro = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["importe"]}))

    assert uno != otro
    assert len({uno, otro}) == 2


def test_las_palabras_recibidas_no_se_modifican():
    palabras = [_palabra("Total", 100, 200), _palabra("neto", 170, 200)]
    copia = list(palabras)

    localizar_region(palabras, _campo(), IMAGEN)

    assert palabras == copia
