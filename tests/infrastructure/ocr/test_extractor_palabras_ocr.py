# tests/infrastructure/ocr/test_extractor_palabras_ocr.py

import pytest
from PIL import Image

from src.infrastructure.ocr import extractor_texto_ocr as extractor
from src.infrastructure.ocr.extractor_texto_ocr import extraer_palabras_ocr

TEXTO_FACTURA = (
    "Factura de energia electrica periodo octubre cliente 12345678 "
    "distribuidora zona norte medidor trifasico"
)


def _datos_con_coordenadas():
    palabras = TEXTO_FACTURA.split()
    cantidad = len(palabras)

    return {
        "text": palabras,
        "block_num": [1] * cantidad,
        "par_num": [1] * cantidad,
        "line_num": [1] * cantidad,
        "conf": [90] * cantidad,
        "left": [300 + indice * 100 for indice in range(cantidad)],
        "top": [150] * cantidad,
        "width": [60] * cantidad,
        "height": [30] * cantidad,
    }


class TesseractFalso:
    def __init__(self, *resultados):
        self.resultados = list(resultados)
        self.llamadas = []

    def __call__(self, imagen, **kwargs):
        self.llamadas.append((imagen, kwargs))
        return self.resultados.pop(0)


@pytest.fixture
def imagen():
    return Image.new("L", (1800, 2550), 255)


@pytest.fixture
def verificaciones(monkeypatch):
    idiomas = []
    monkeypatch.setattr(extractor, "verificar_tesseract", idiomas.append)
    return idiomas


def _tesseract(monkeypatch, *resultados):
    falso = TesseractFalso(*resultados)
    monkeypatch.setattr(extractor.pytesseract, "image_to_data", falso)
    return falso


def test_extrae_palabras_con_coordenadas_para_cammesa(
    monkeypatch, verificaciones, imagen
):
    _tesseract(monkeypatch, _datos_con_coordenadas())

    palabras = extraer_palabras_ocr([imagen])

    assert len(palabras) == len(TEXTO_FACTURA.split())
    assert palabras[0]["text"] == "Factura"
    assert palabras[0]["x0"] == pytest.approx(72)
    assert palabras[0]["top"] == pytest.approx(36)
    assert palabras[0]["width"] == pytest.approx(14.4)
    assert palabras[0]["height"] == pytest.approx(7.2)
    assert palabras[0]["page_num"] == 1


def test_convierte_coordenadas_segun_el_dpi_utilizado(
    monkeypatch, verificaciones, imagen
):
    _tesseract(monkeypatch, _datos_con_coordenadas())

    palabras = extraer_palabras_ocr([imagen], dpi=150)

    assert palabras[0]["x0"] == pytest.approx(144)
    assert palabras[0]["top"] == pytest.approx(72)


def test_conserva_la_numeracion_original_de_las_paginas(
    monkeypatch, verificaciones, imagen
):
    falso = _tesseract(
        monkeypatch,
        _datos_con_coordenadas(),
        _datos_con_coordenadas(),
    )

    palabras = extraer_palabras_ocr(
        [imagen, imagen],
        numeros_paginas=[2, 6],
    )

    assert {palabra["page_num"] for palabra in palabras} == {2, 6}
    assert len(falso.llamadas) == 2


def test_ejecuta_tesseract_una_sola_vez_por_pagina(
    monkeypatch, verificaciones, imagen
):
    falso = _tesseract(
        monkeypatch,
        _datos_con_coordenadas(),
        _datos_con_coordenadas(),
    )

    extraer_palabras_ocr([imagen, imagen])

    assert len(falso.llamadas) == 2


def test_omite_filas_sin_palabra_o_sin_confianza_valida(
    monkeypatch, verificaciones, imagen
):
    datos = _datos_con_coordenadas()

    # Se agregan palabras para que el texto restante supere
    # el mínimo de 100 caracteres exigido por la validación OCR.
    datos["text"].extend(
        ["factura", "electrica", "consumo", "mensual", "distribuidora"]
    )
    for clave in ("block_num", "par_num", "line_num", "conf", "left", "top", "width", "height"):
        datos[clave].extend(
            [datos[clave][-1]] * 5
        )

    datos["text"][0] = ""
    datos["conf"][1] = -1

    _tesseract(monkeypatch, datos)

    palabras = extraer_palabras_ocr([imagen])

    assert len(palabras) == len(datos["text"]) - 2
    assert all(palabra["text"].strip() for palabra in palabras)
    assert all(palabra["conf"] >= 0 for palabra in palabras)


@pytest.mark.parametrize("dpi", [0, -1, float("nan"), float("inf")])
def test_rechaza_dpi_invalido(dpi, imagen, verificaciones):
    with pytest.raises(ValueError, match="dpi"):
        extraer_palabras_ocr([imagen], dpi=dpi)


def test_rechaza_numeros_de_pagina_cuya_cantidad_no_coincide(
    imagen, verificaciones
):
    with pytest.raises(ValueError, match="un número de página"):
        extraer_palabras_ocr(
            [imagen, imagen],
            numeros_paginas=[3],
        )


@pytest.mark.parametrize(
    "numeros",
    [
        [0],
        [-1],
        [True],
        [1.5],
        [1, 1],
    ],
)
def test_rechaza_numeros_de_pagina_invalidos(
    numeros, imagen, verificaciones
):
    paginas = [imagen] * len(numeros)

    with pytest.raises(ValueError, match="página"):
        extraer_palabras_ocr(
            paginas,
            numeros_paginas=numeros,
        )


def test_verifica_tesseract_antes_de_ejecutar_ocr(
    monkeypatch, imagen
):
    orden = []
    monkeypatch.setattr(
        extractor,
        "verificar_tesseract",
        lambda idioma: orden.append(("verificar", idioma)),
    )

    def reconocer(_imagen, **kwargs):
        orden.append(("ocr", kwargs["lang"]))
        return _datos_con_coordenadas()

    monkeypatch.setattr(extractor.pytesseract, "image_to_data", reconocer)

    extraer_palabras_ocr([imagen], idioma="spa+eng")

    assert orden == [
        ("verificar", "spa+eng"),
        ("ocr", "spa+eng"),
    ]
