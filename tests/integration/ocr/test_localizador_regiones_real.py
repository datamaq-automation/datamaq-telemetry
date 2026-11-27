"""tests/integration/ocr/test_localizador_regiones_real.py — la geometría y el localizador con el Tesseract REAL.

Los tests unitarios usan cajas artificiales. Aquí se comprueba, sobre una página SINTÉTICA, que las cajas que
entrega Tesseract (a través de `reconocer_palabras`) permiten ubicar una etiqueta y que la región calculada contiene
el valor. La verdad de referencia no sale del OCR: se calcula con `ImageDraw.textbbox`, es decir, de dónde se dibujó
cada texto. Solo se lee la página completa: todavía no se hace OCR de las regiones.

Si `tesseract` no está en el PATH, el módulo se OMITE.
"""

import shutil

import pytest
from PIL import Image, ImageDraw, ImageFont

from src.infrastructure.ocr.extractor_texto_ocr import reconocer_palabras
from src.infrastructure.ocr.localizador_regiones import (
    Caja,
    ConfiguracionCampo,
    Direccion,
    EstadoLocalizacion,
    localizar_region,
    localizar_regiones,
)

pytestmark = pytest.mark.skipif(
    shutil.which("tesseract") is None,
    reason="Tesseract no está instalado (no figura en el PATH): no se puede ubicar regiones con el motor real.",
)

ANCHO, ALTO = 1240, 1754  # A4 a 150 DPI
TAMANO_LETRA = 28
IOU_MINIMO = 0.6  # solapamiento mínimo entre la caja de la etiqueta que midió el OCR y la que se dibujó

FUENTE = ImageFont.load_default(size=TAMANO_LETRA)
ETIQUETA_TOTAL = "TOTAL A PAGAR"
ETIQUETA_FECHA = "Fecha de emision"
# Origen de cada texto dibujado: (x, y). El valor del total va en la misma línea; el de la fecha, debajo.
ORIGEN_TOTAL = (100, 1500)
ORIGEN_FECHA = (700, 300)
SEPARACION_TOTAL = "  "
VALOR_TOTAL = "1.500.000,50"
VALOR_FECHA = "15/11/2026"


def _pagina() -> Image.Image:
    pagina = Image.new("L", (ANCHO, ALTO), 255)
    lapiz = ImageDraw.Draw(pagina)
    lapiz.text((100, 120), "EMPRESA DISTRIBUIDORA SINTETICA", fill=0, font=FUENTE)
    for numero in range(10):  # renglones de relleno
        lapiz.text(
            (100, 500 + 90 * numero), "Cargo variable por energia consumida en el periodo 123 456", fill=0, font=FUENTE
        )
    lapiz.text(ORIGEN_TOTAL, f"{ETIQUETA_TOTAL}{SEPARACION_TOTAL}{VALOR_TOTAL}", fill=0, font=FUENTE)
    lapiz.text(ORIGEN_FECHA, ETIQUETA_FECHA, fill=0, font=FUENTE)
    lapiz.text((ORIGEN_FECHA[0], ORIGEN_FECHA[1] + 60), VALOR_FECHA, fill=0, font=FUENTE)
    return pagina


def _caja_dibujada(texto: str, origen: tuple[int, int]) -> Caja:
    izquierda, arriba, derecha, abajo = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox(origen, texto, font=FUENTE)
    return Caja(izquierda, arriba, derecha, abajo)


def _centro_dentro(caja: Caja, region: Caja) -> bool:
    x, y = (caja.izquierda + caja.derecha) / 2, (caja.arriba + caja.abajo) / 2
    return region.izquierda <= x < region.derecha and region.arriba <= y < region.abajo


def _iou(a: Caja, b: Caja) -> float:
    ancho = min(a.derecha, b.derecha) - max(a.izquierda, b.izquierda)
    alto = min(a.abajo, b.abajo) - max(a.arriba, b.arriba)
    interseccion = max(0, ancho) * max(0, alto)
    return interseccion / (a.ancho * a.alto + b.ancho * b.alto - interseccion)


@pytest.fixture(scope="module")
def palabras():
    return reconocer_palabras(_pagina())


CAMPO_TOTAL = ConfiguracionCampo("total", ("total a pagar",), Direccion.DERECHA, largo_en_alturas=12)
CAMPO_FECHA = ConfiguracionCampo(
    "fecha", ("fecha de emision",), Direccion.DEBAJO, largo_en_alturas=3, margen_en_alturas=1
)


def test_tesseract_entrega_cajas_validas_dentro_de_la_pagina(palabras):
    assert palabras
    assert all(p.tiene_caja_valida for p in palabras)
    assert all(p.derecha <= ANCHO and p.abajo <= ALTO for p in palabras)
    assert all(0 <= p.confianza <= 100 for p in palabras)


def test_la_etiqueta_se_ubica_donde_se_dibujo(palabras):
    resultado = localizar_region(palabras, CAMPO_TOTAL, (ANCHO, ALTO))

    assert resultado.estado is EstadoLocalizacion.ENCONTRADA
    assert resultado.region is not None
    assert _iou(resultado.region.etiqueta, _caja_dibujada(ETIQUETA_TOTAL, ORIGEN_TOTAL)) >= IOU_MINIMO


def test_la_region_a_la_derecha_contiene_el_valor_dibujado(palabras):
    resultado = localizar_region(palabras, CAMPO_TOTAL, (ANCHO, ALTO))

    valor = _caja_dibujada(
        VALOR_TOTAL, (ORIGEN_TOTAL[0] + int(FUENTE.getlength(ETIQUETA_TOTAL + SEPARACION_TOTAL)), ORIGEN_TOTAL[1])
    )
    assert resultado.region is not None
    assert _centro_dentro(valor, resultado.region.region)


def test_la_region_debajo_contiene_el_valor_dibujado(palabras):
    resultado = localizar_region(palabras, CAMPO_FECHA, (ANCHO, ALTO))

    valor = _caja_dibujada(VALOR_FECHA, (ORIGEN_FECHA[0], ORIGEN_FECHA[1] + 60))
    assert resultado.estado is EstadoLocalizacion.ENCONTRADA
    assert resultado.region is not None
    assert _centro_dentro(valor, resultado.region.region)


def test_la_region_no_incluye_el_texto_de_otros_campos(palabras):
    total = localizar_region(palabras, CAMPO_TOTAL, (ANCHO, ALTO))
    fecha_dibujada = _caja_dibujada(VALOR_FECHA, (ORIGEN_FECHA[0], ORIGEN_FECHA[1] + 60))

    assert total.region is not None
    assert not _centro_dentro(fecha_dibujada, total.region.region)


def test_una_etiqueta_que_no_esta_en_la_pagina_no_se_encuentra(palabras):
    inexistente = ConfiguracionCampo("otro", ("numero de medidor",), Direccion.DERECHA, largo_en_alturas=5)

    assert localizar_region(palabras, inexistente, (ANCHO, ALTO)).estado is EstadoLocalizacion.NO_ENCONTRADA


def test_se_pueden_localizar_varios_campos_a_la_vez(palabras):
    resultados = localizar_regiones(palabras, [CAMPO_TOTAL, CAMPO_FECHA], (ANCHO, ALTO))

    assert {nombre: r.estado for nombre, r in resultados.items()} == {
        "total": EstadoLocalizacion.ENCONTRADA,
        "fecha": EstadoLocalizacion.ENCONTRADA,
    }
