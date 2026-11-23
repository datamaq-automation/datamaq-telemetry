"""tests/integration/ocr/test_lector_regiones_real.py — lectura de regiones con el Tesseract REAL.

Sobre una página SINTÉTICA se ubica cada campo con el localizador (a partir del OCR de la página completa) y luego se
lee su región por separado con `leer_region`. Se comprueba que la lectura sea correcta en condiciones limpias, con
umbrales amplios. NO se afirma que leer por regiones sea mejor que leer la página entera, y con datos sintéticos
no permite concluir nada sobre facturas reales.

Si `tesseract` no está en el PATH, el módulo se OMITE.
"""

import shutil

import pytest
from PIL import Image, ImageDraw, ImageFont

from src.infrastructure.ocr.extractor_texto_ocr import reconocer_palabras
from src.infrastructure.ocr.lector_regiones import MODO_BLOQUE, ConfiguracionLectura, leer_region
from src.infrastructure.ocr.localizador_regiones import (
    Caja,
    ConfiguracionCampo,
    Direccion,
    localizar_region,
)

pytestmark = pytest.mark.skipif(
    shutil.which("tesseract") is None,
    reason="Tesseract no está instalado (no figura en el PATH): no se puede leer regiones con el motor real.",
)

ANCHO, ALTO = 1240, 1754  # A4 a 150 DPI
FUENTE = ImageFont.load_default(size=28)
VALOR_TOTAL = "1.500.000,50"
VALOR_FECHA = "15/11/2026"
VALOR_CLIENTE = "12345678"
VALOR_FACTURA = "0001-00012345"
CONFIANZA_MINIMA = 50.0  # umbral amplio: en condiciones limpias Tesseract da valores muy superiores

CAMPO_TOTAL = ConfiguracionCampo("total", ("total a pagar",), Direccion.DERECHA, largo_en_alturas=12)
CAMPO_FECHA = ConfiguracionCampo(
    "fecha", ("fecha de emision",), Direccion.DEBAJO, largo_en_alturas=3, margen_en_alturas=1
)
CAMPO_CLIENTE = ConfiguracionCampo("cliente", ("numero de cliente",), Direccion.DERECHA, largo_en_alturas=8)
CAMPO_FACTURA = ConfiguracionCampo("factura", ("numero de factura",), Direccion.DERECHA, largo_en_alturas=10)


def _pagina() -> Image.Image:
    pagina = Image.new("L", (ANCHO, ALTO), 255)
    lapiz = ImageDraw.Draw(pagina)
    lapiz.text((100, 120), "EMPRESA DISTRIBUIDORA SINTETICA", fill=0, font=FUENTE)
    for numero in range(10):  # renglones de relleno
        lapiz.text(
            (100, 500 + 90 * numero), "Cargo variable por energia consumida en el periodo 123 456", fill=0, font=FUENTE
        )
    lapiz.text((100, 1500), f"TOTAL A PAGAR  {VALOR_TOTAL}", fill=0, font=FUENTE)
    lapiz.text((100, 220), f"Numero de cliente  {VALOR_CLIENTE}", fill=0, font=FUENTE)
    lapiz.text((100, 300), f"Numero de factura  {VALOR_FACTURA}", fill=0, font=FUENTE)
    lapiz.text((700, 300), "Fecha de emision", fill=0, font=FUENTE)
    lapiz.text((700, 360), VALOR_FECHA, fill=0, font=FUENTE)
    return pagina


@pytest.fixture(scope="module")
def pagina():
    return _pagina()


@pytest.fixture(scope="module")
def palabras(pagina):
    return reconocer_palabras(pagina)


def _region(palabras, campo):
    resultado = localizar_region(palabras, campo, (ANCHO, ALTO))
    assert resultado.region is not None, f"no se encontró la región de {campo.nombre}"
    return resultado.region


def test_lee_el_valor_del_total_en_su_region(pagina, palabras):
    lectura = leer_region(pagina, _region(palabras, CAMPO_TOTAL))

    assert lectura.campo == "total"
    assert lectura.texto == VALOR_TOTAL
    assert lectura.confianza is not None and lectura.confianza >= CONFIANZA_MINIMA


def test_lee_el_valor_de_la_fecha_en_su_region(pagina, palabras):
    lectura = leer_region(pagina, _region(palabras, CAMPO_FECHA))

    assert lectura.texto == VALOR_FECHA
    assert lectura.confianza is not None and lectura.confianza >= CONFIANZA_MINIMA


def test_lee_el_numero_de_cliente_en_su_region(pagina, palabras):
    lectura = leer_region(pagina, _region(palabras, CAMPO_CLIENTE))

    assert lectura.campo == "cliente"
    assert lectura.texto == VALOR_CLIENTE
    assert lectura.confianza is not None and lectura.confianza >= CONFIANZA_MINIMA


def test_lee_el_numero_de_factura_con_su_guion_pero_con_una_confianza_baja(pagina, palabras):
    """Limitación conocida: el texto es correcto, pero Tesseract informa una confianza baja (34 medido) para un número con guion."""
    lectura = leer_region(pagina, _region(palabras, CAMPO_FACTURA))

    assert lectura.texto == VALOR_FACTURA
    assert lectura.confianza is not None and lectura.confianza < CONFIANZA_MINIMA  # no sirve como señal de acierto


def test_las_palabras_leidas_quedan_dentro_del_recorte(pagina, palabras):
    lectura = leer_region(pagina, _region(palabras, CAMPO_TOTAL))

    assert lectura.palabras
    assert all(
        p.derecha <= lectura.caja.ancho + 2 and p.abajo <= lectura.caja.alto + 2 for p in lectura.palabras
    )  # tolerancia de 2 px por el redondeo de la reducción de escala


def test_con_la_lista_blanca_numerica_el_total_sigue_leyendose_bien(pagina, palabras):
    configuracion = ConfiguracionLectura(caracteres_permitidos="0123456789.,/")

    lectura = leer_region(pagina, _region(palabras, CAMPO_TOTAL), configuracion=configuracion)

    assert lectura.texto == VALOR_TOTAL


EN_BLANCO = Caja(1050, 1000, 1200, 1100)  # a la derecha de los renglones de relleno
CONFIANZA_DE_UN_FANTASMA = 60.0  # lo que lee Tesseract en una zona blanca queda muy por debajo (37 a 51 medido)


def test_la_zona_elegida_como_blanca_es_realmente_blanca(pagina):
    recorte = pagina.crop((EN_BLANCO.izquierda, EN_BLANCO.arriba, EN_BLANCO.derecha, EN_BLANCO.abajo))

    assert recorte.getextrema() == (255, 255)


def test_un_recorte_en_blanco_en_modo_bloque_no_devuelve_texto(pagina):
    lectura = leer_region(pagina, EN_BLANCO, configuracion=ConfiguracionLectura(modo_segmentacion=MODO_BLOQUE))

    assert lectura.texto == ""
    assert lectura.confianza is None
    assert lectura.palabras == ()


def test_un_recorte_en_blanco_en_modo_una_linea_puede_inventar_texto_pero_con_confianza_baja(pagina):
    """Limitación conocida: con `--psm 7` Tesseract fuerza una línea y lee un carácter inexistente ("o")."""
    lectura = leer_region(pagina, EN_BLANCO)

    assert lectura.confianza is None or lectura.confianza < CONFIANZA_DE_UN_FANTASMA


def test_no_modifica_la_pagina(pagina, palabras):
    antes = pagina.tobytes()

    leer_region(pagina, _region(palabras, CAMPO_TOTAL))

    assert pagina.tobytes() == antes
