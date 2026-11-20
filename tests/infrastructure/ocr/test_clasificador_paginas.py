# tests/infrastructure/ocr/test_clasificador_paginas.py

import io

import pytest
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.ocr.clasificador_paginas import (
    TipoPagina,
    clasificar_paginas_pdf,
)


def _crear_imagen(ilegible: bool = False) -> bytes:
    """Genera una imagen sintética escaneada o de contraste insuficiente."""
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
    """Genera un PDF con páginas nativas, escaneadas o ilegibles."""
    buffer = io.BytesIO()
    lienzo = canvas.Canvas(buffer, pagesize=A4)
    ancho, alto = A4

    for numero, tipo in enumerate(tipos, start=1):
        if tipo == "nativa":
            lienzo.setFont("Helvetica", 24)
            lienzo.drawString(72, alto - 100, f"Factura nativa numero {numero}")
        else:
            imagen = _crear_imagen(ilegible=tipo == "ilegible")
            lienzo.drawImage(
                ImageReader(io.BytesIO(imagen)),
                0,
                0,
                width=ancho,
                height=alto,
            )

        lienzo.showPage()

    lienzo.save()
    return buffer.getvalue()


def test_clasifica_pdf_nativo_sin_requerir_ocr():
    resultados = clasificar_paginas_pdf(_crear_pdf(["nativa"]))

    assert len(resultados) == 1
    assert resultados[0].tipo == TipoPagina.NATIVA
    assert resultados[0].requiere_ocr is False
    assert resultados[0].caracteres_extraidos >= 20
    assert resultados[0].resolucion_dpi is None
    assert resultados[0].contraste is None


def test_clasifica_pdf_escaneado_que_cumple_calidad_minima():
    resultados = clasificar_paginas_pdf(_crear_pdf(["escaneada"]))

    assert len(resultados) == 1
    assert resultados[0].tipo == TipoPagina.ESCANEADA
    assert resultados[0].requiere_ocr is True
    assert resultados[0].caracteres_extraidos == 0
    assert resultados[0].resolucion_dpi >= 150
    assert resultados[0].contraste >= 15


def test_clasifica_pdf_ilegible_por_contraste_insuficiente():
    resultados = clasificar_paginas_pdf(_crear_pdf(["ilegible"]))

    assert len(resultados) == 1
    assert resultados[0].tipo == TipoPagina.ILEGIBLE
    assert resultados[0].requiere_ocr is False
    assert resultados[0].contraste < 15


def test_clasifica_individualmente_las_paginas_de_un_pdf_mixto():
    resultados = clasificar_paginas_pdf(
        _crear_pdf(["nativa", "escaneada", "ilegible"])
    )

    assert [resultado.numero for resultado in resultados] == [1, 2, 3]
    assert [resultado.tipo for resultado in resultados] == [
        TipoPagina.NATIVA,
        TipoPagina.ESCANEADA,
        TipoPagina.ILEGIBLE,
    ]
    assert [resultado.requiere_ocr for resultado in resultados] == [
        False,
        True,
        False,
    ]


def test_clasifica_pdf_de_seis_paginas_con_una_sola_escaneada():
    contenido = _crear_pdf(
        ["nativa", "nativa", "nativa", "nativa", "nativa", "escaneada"]
    )

    resultados = clasificar_paginas_pdf(contenido)

    assert len(resultados) == 6
    assert [resultado.numero for resultado in resultados] == [
        1,
        2,
        3,
        4,
        5,
        6,
    ]
    assert [resultado.tipo for resultado in resultados] == [
        TipoPagina.NATIVA,
        TipoPagina.NATIVA,
        TipoPagina.NATIVA,
        TipoPagina.NATIVA,
        TipoPagina.NATIVA,
        TipoPagina.ESCANEADA,
    ]
    assert [resultado.requiere_ocr for resultado in resultados] == [
        False,
        False,
        False,
        False,
        False,
        True,
    ]


def test_rechaza_pdf_con_seis_paginas_que_necesitan_ocr():
    contenido = _crear_pdf(["escaneada"] * 6)

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="límite"):
        clasificar_paginas_pdf(contenido)


def test_rechaza_contenido_vacio():
    with pytest.raises(ValueError, match="vacío"):
        clasificar_paginas_pdf(b"")


@pytest.mark.parametrize(
    ("argumento", "valor", "mensaje"),
    [
        ("caracteres_minimos", -1, "caracteres"),
        ("dpi_minimos", 0, "DPI"),
        ("contraste_minimo", -1, "contraste"),
    ],
)
def test_rechaza_umbrales_invalidos(argumento, valor, mensaje):
    with pytest.raises(ValueError, match=mensaje):
        clasificar_paginas_pdf(_crear_pdf(["nativa"]), **{argumento: valor})


def test_clasifica_pdf_nativo_de_mas_de_cinco_paginas_sin_rasterizar():
    contenido = _crear_pdf(["nativa"] * 6)

    resultados = clasificar_paginas_pdf(contenido)

    assert len(resultados) == 6
    assert all(resultado.tipo == TipoPagina.NATIVA for resultado in resultados)
