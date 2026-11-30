# tests/infrastructure/ocr/test_extractor_palabras_ocr.py
"""Pruebas de extracción OCR de palabras con coordenadas y página."""

from unittest.mock import Mock

import pytest
from PIL import Image

from src.domain.telemetria.exceptions import OcrTiempoExcedidoError
from src.infrastructure.ocr import extractor_texto_ocr as modulo
from src.infrastructure.ocr.palabras_ocr import PalabraOcr


def _palabra(texto: str = "Total") -> PalabraOcr:
    return PalabraOcr(
        texto=texto,
        izquierda=20,
        arriba=40,
        ancho=60,
        alto=12,
        confianza=91.5,
        bloque=2,
        parrafo=3,
        linea=4,
    )


def test_convierte_cajas_a_coordenadas_pdf_y_conserva_numeros_de_pagina(monkeypatch):
    paginas = [Image.new("L", (80, 80)) for _ in range(2)]
    reconocer = Mock(side_effect=[[_palabra()], [_palabra("Vencimiento")]])
    verificar = Mock()
    monkeypatch.setattr(modulo, "reconocer_palabras", reconocer)
    monkeypatch.setattr(modulo, "verificar_tesseract", verificar)

    palabras = modulo.extraer_palabras_ocr(paginas, dpi=144, numeros_paginas=[2, 5])

    assert palabras == [
        {
            "text": "Total",
            "x0": 10,
            "top": 20,
            "x1": 40,
            "bottom": 26,
            "width": 30,
            "height": 6,
            "conf": 91.5,
            "page_num": 2,
            "block_num": 2,
            "par_num": 3,
            "line_num": 4,
        },
        {
            "text": "Vencimiento",
            "x0": 10,
            "top": 20,
            "x1": 40,
            "bottom": 26,
            "width": 30,
            "height": 6,
            "conf": 91.5,
            "page_num": 5,
            "block_num": 2,
            "par_num": 3,
            "line_num": 4,
        },
    ]
    verificar.assert_called_once_with(modulo.IDIOMA_POR_DEFECTO)
    assert [llamada.kwargs["verificar"] for llamada in reconocer.call_args_list] == [False, False]


def test_usa_numeracion_secuencial_y_conserva_coordenadas_a_72_dpi(monkeypatch):
    monkeypatch.setattr(modulo, "verificar_tesseract", Mock())
    monkeypatch.setattr(modulo, "reconocer_palabras", Mock(return_value=[_palabra()]))

    palabras = modulo.extraer_palabras_ocr([Image.new("L", (80, 80))], dpi=72)

    assert palabras[0]["page_num"] == 1
    assert (palabras[0]["x0"], palabras[0]["top"], palabras[0]["x1"], palabras[0]["bottom"]) == (
        20,
        40,
        80,
        52,
    )


def test_rechaza_lista_de_paginas_vacia_antes_de_verificar_tesseract(monkeypatch):
    verificar = Mock()
    monkeypatch.setattr(modulo, "verificar_tesseract", verificar)

    with pytest.raises(ValueError, match="paginas"):
        modulo.extraer_palabras_ocr([])

    verificar.assert_not_called()


@pytest.mark.parametrize("dpi", [0, -1, float("nan"), float("inf")])
def test_rechaza_dpi_invalido(dpi):
    with pytest.raises(ValueError, match="dpi"):
        modulo.extraer_palabras_ocr([Image.new("L", (5, 5))], dpi=dpi)


@pytest.mark.parametrize(
    "numeros",
    [[], [0], [-1], [True], [1, 1]],
)
def test_rechaza_numeros_de_pagina_invalidos(numeros):
    paginas = [Image.new("L", (5, 5)) for _ in range(max(1, len(numeros)))]
    with pytest.raises(ValueError, match=r"número de página|enteros positivos|repetirse"):
        modulo.extraer_palabras_ocr(paginas, numeros_paginas=numeros)


def test_rechaza_cantidad_de_numeros_de_pagina_distinta_a_las_imagenes():
    paginas = [Image.new("L", (5, 5))]
    with pytest.raises(ValueError, match="un número de página"):
        modulo.extraer_palabras_ocr(paginas, numeros_paginas=[1, 2])


def test_detiene_el_documento_al_agotarse_el_timeout_total(monkeypatch):
    paginas = [Image.new("L", (5, 5)) for _ in range(2)]
    reconocer = Mock(return_value=[])
    monkeypatch.setattr(modulo, "verificar_tesseract", Mock())
    monkeypatch.setattr(modulo, "reconocer_palabras", reconocer)
    monkeypatch.setattr(modulo.time, "monotonic", Mock(side_effect=[0.0, 0.1, 1.1]))

    with pytest.raises(OcrTiempoExcedidoError, match=r"total máximo.*página 2"):
        modulo.extraer_palabras_ocr(paginas, timeout_pagina_s=10, timeout_total_s=1)

    reconocer.assert_called_once()
