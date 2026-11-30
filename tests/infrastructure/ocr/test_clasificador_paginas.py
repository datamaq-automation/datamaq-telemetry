# tests/infrastructure/ocr/test_clasificador_paginas.py
"""Pruebas del clasificador de páginas PDF para OCR."""

import io

import pytest
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.ocr.clasificador_paginas import TipoPagina, clasificar_paginas_pdf


def _crear_imagen(ilegible: bool = False) -> bytes:
    imagen = Image.new("RGB", (1800, 2550), (240, 240, 240) if ilegible else "white")
    if not ilegible:
        dibujo = ImageDraw.Draw(imagen)
        for y in range(200, 2300, 150):
            dibujo.rectangle((150, y, 1650, y + 12), fill="black")
        dibujo.rectangle((150, 150, 1650, 180), fill="black")
    buffer = io.BytesIO()
    imagen.save(buffer, format="PNG")
    return buffer.getvalue()


def _crear_pdf(tipos: list[str]) -> bytes:
    buffer = io.BytesIO()
    lienzo = canvas.Canvas(buffer, pagesize=A4)
    ancho, alto = A4
    for numero, tipo in enumerate(tipos, start=1):
        if tipo == "nativa":
            lienzo.setFont("Helvetica", 24)
            lienzo.drawString(72, alto - 100, f"Factura nativa numero {numero}")
        else:
            imagen = _crear_imagen(ilegible=tipo == "ilegible")
            lienzo.drawImage(ImageReader(io.BytesIO(imagen)), 0, 0, width=ancho, height=alto)
        lienzo.showPage()
    lienzo.save()
    return buffer.getvalue()


def test_clasifica_pdf_nativo_sin_requerir_ocr():
    resultado = clasificar_paginas_pdf(_crear_pdf(["nativa"]))[0]
    assert resultado.tipo == TipoPagina.NATIVA
    assert not resultado.requiere_ocr
    assert resultado.caracteres_extraidos >= 20
    assert resultado.resolucion_dpi is None
    assert resultado.contraste is None


def test_clasifica_pdf_escaneado_que_cumple_calidad_minima():
    resultado = clasificar_paginas_pdf(_crear_pdf(["escaneada"]))[0]
    assert resultado.tipo == TipoPagina.ESCANEADA
    assert resultado.requiere_ocr
    assert resultado.resolucion_dpi >= 150
    assert resultado.contraste >= 15


def test_clasifica_pdf_ilegible_por_contraste_insuficiente():
    resultado = clasificar_paginas_pdf(_crear_pdf(["ilegible"]))[0]
    assert resultado.tipo == TipoPagina.ILEGIBLE
    assert not resultado.requiere_ocr
    assert resultado.contraste < 15


def test_clasifica_individualmente_paginas_de_un_pdf_mixto():
    resultados = clasificar_paginas_pdf(_crear_pdf(["nativa", "escaneada", "ilegible"]))
    assert [resultado.numero for resultado in resultados] == [1, 2, 3]
    assert [resultado.tipo for resultado in resultados] == [
        TipoPagina.NATIVA,
        TipoPagina.ESCANEADA,
        TipoPagina.ILEGIBLE,
    ]


def test_clasifica_pdf_de_seis_paginas_con_una_sola_escaneada():
    tipos = ["nativa"] * 5 + ["escaneada"]
    resultados = clasificar_paginas_pdf(_crear_pdf(tipos))
    assert len(resultados) == 6
    assert [resultado.requiere_ocr for resultado in resultados] == [False] * 5 + [True]


def test_rechaza_seis_paginas_que_necesitan_ocr():
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="límite"):
        clasificar_paginas_pdf(_crear_pdf(["escaneada"] * 6))


def test_rechaza_contenido_vacio():
    with pytest.raises(ValueError, match="vacío"):
        clasificar_paginas_pdf(b"")


@pytest.mark.parametrize(
    ("argumento", "valor", "mensaje"),
    [("caracteres_minimos", -1, "caracteres"), ("dpi_minimos", 0, "DPI"), ("contraste_minimo", -1, "contraste")],
)
def test_rechaza_umbrales_invalidos(argumento, valor, mensaje):
    with pytest.raises(ValueError, match=mensaje):
        clasificar_paginas_pdf(_crear_pdf(["nativa"]), **{argumento: valor})


def test_clasifica_pdf_nativo_de_mas_de_cinco_paginas_sin_rasterizar():
    resultados = clasificar_paginas_pdf(_crear_pdf(["nativa"] * 6))
    assert len(resultados) == 6
    assert all(resultado.tipo == TipoPagina.NATIVA for resultado in resultados)
