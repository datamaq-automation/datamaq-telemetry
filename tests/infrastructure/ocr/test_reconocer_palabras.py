"""tests/infrastructure/ocr/test_reconocer_palabras.py — `reconocer_palabras`, con Tesseract simulado."""

import pytest
from PIL import Image

from src.domain.telemetria.exceptions import OcrNoDisponibleError, OcrTiempoExcedidoError
from src.infrastructure.ocr import extractor_texto_ocr as extractor
from src.infrastructure.ocr.extractor_texto_ocr import TIMEOUT_PAGINA_S, reconocer_palabras
from src.infrastructure.ocr.palabras_ocr import PalabraOcr

DATOS = {
    "text": ["", "Total", "1500"],
    "left": [0, 100, 170],
    "top": [0, 200, 200],
    "width": [800, 60, 50],
    "height": [600, 20, 20],
    "conf": [-1, 93, 88],
    "block_num": [1, 1, 1],
    "par_num": [0, 1, 1],
    "line_num": [0, 1, 1],
}


class TesseractFalso:
    def __init__(self, resultado):
        self.resultado = resultado
        self.llamadas = []

    def __call__(self, imagen, **kwargs):
        self.llamadas.append((imagen, kwargs))
        if isinstance(self.resultado, BaseException):
            raise self.resultado
        return self.resultado


@pytest.fixture
def imagen():
    return Image.new("L", (20, 20), 255)


@pytest.fixture
def verificaciones(monkeypatch):
    idiomas = []
    monkeypatch.setattr(extractor, "verificar_tesseract", idiomas.append)
    return idiomas


def _tesseract(monkeypatch, resultado):
    falso = TesseractFalso(resultado)
    monkeypatch.setattr(extractor.pytesseract, "image_to_data", falso)
    return falso


def test_devuelve_las_palabras_con_su_caja(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, DATOS)

    assert reconocer_palabras(imagen) == [
        PalabraOcr("Total", 100, 200, 60, 20, 93.0, 1, 1, 1),
        PalabraOcr("1500", 170, 200, 50, 20, 88.0, 1, 1, 1),
    ]


def test_verifica_tesseract_y_lo_ejecuta_con_el_idioma_la_salida_en_diccionario_y_un_tope_de_tiempo(
    monkeypatch, verificaciones, imagen
):
    falso = _tesseract(monkeypatch, DATOS)

    reconocer_palabras(imagen)

    assert verificaciones == ["spa"]
    ((imagen_enviada, kwargs),) = falso.llamadas
    assert imagen_enviada is imagen
    assert kwargs["lang"] == "spa"
    assert kwargs["output_type"] == extractor.pytesseract.Output.DICT
    assert kwargs["timeout"] == TIMEOUT_PAGINA_S


def test_acepta_otro_idioma_y_otro_tiempo_maximo(monkeypatch, verificaciones, imagen):
    falso = _tesseract(monkeypatch, DATOS)

    reconocer_palabras(imagen, idioma="spa+eng", timeout_s=5)

    assert verificaciones == ["spa+eng"]
    assert falso.llamadas[0][1]["lang"] == "spa+eng"
    assert falso.llamadas[0][1]["timeout"] == 5


def test_si_tesseract_no_esta_disponible_no_se_ejecuta_el_reconocimiento(monkeypatch, imagen):
    def verificar_que_falla(idioma):
        raise OcrNoDisponibleError("Tesseract no está instalado.")

    monkeypatch.setattr(extractor, "verificar_tesseract", verificar_que_falla)
    falso = _tesseract(monkeypatch, DATOS)

    with pytest.raises(OcrNoDisponibleError):
        reconocer_palabras(imagen)

    assert falso.llamadas == []


def test_el_tiempo_agotado_se_traduce_a_ocr_tiempo_excedido(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, RuntimeError("Tesseract process timeout"))

    with pytest.raises(OcrTiempoExcedidoError, match="superó el tiempo máximo de 5 s"):
        reconocer_palabras(imagen, timeout_s=5)


def test_un_fallo_de_tesseract_se_traduce_a_ocr_no_disponible(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, OSError("no se puede ejecutar"))

    with pytest.raises(OcrNoDisponibleError):
        reconocer_palabras(imagen)


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_un_tiempo_maximo_invalido_se_rechaza_antes_de_verificar_tesseract(monkeypatch, imagen, timeout):
    llamadas = []
    monkeypatch.setattr(extractor, "verificar_tesseract", llamadas.append)

    with pytest.raises(ValueError, match="timeout_s"):
        reconocer_palabras(imagen, timeout_s=timeout)

    assert llamadas == []


def test_una_pagina_sin_palabras_devuelve_una_lista_vacia(monkeypatch, verificaciones, imagen):
    vacia = {nombre: valores[:1] for nombre, valores in DATOS.items()}  # solo la fila estructural
    _tesseract(monkeypatch, vacia)

    assert reconocer_palabras(imagen) == []


def test_sin_configuracion_no_se_pasa_el_argumento_config_a_tesseract(monkeypatch, verificaciones, imagen):
    falso = _tesseract(monkeypatch, DATOS)

    reconocer_palabras(imagen)

    assert "config" not in falso.llamadas[0][1]


def test_la_configuracion_se_pasa_a_tesseract_tal_cual(monkeypatch, verificaciones, imagen):
    falso = _tesseract(monkeypatch, DATOS)

    reconocer_palabras(imagen, configuracion="--psm 7")

    assert falso.llamadas[0][1]["config"] == "--psm 7"


def test_con_verificar_false_no_se_consulta_tesseract_pero_se_ejecuta_igual(monkeypatch, verificaciones, imagen):
    falso = _tesseract(monkeypatch, DATOS)

    palabras = reconocer_palabras(imagen, verificar=False)

    assert verificaciones == []
    assert len(falso.llamadas) == 1
    assert [p.texto for p in palabras] == ["Total", "1500"]


def test_con_verificar_false_un_tesseract_ausente_sigue_traduciendose_a_ocr_no_disponible(
    monkeypatch, verificaciones, imagen
):
    _tesseract(monkeypatch, OSError("no se puede ejecutar"))

    with pytest.raises(OcrNoDisponibleError):
        reconocer_palabras(imagen, verificar=False)


def test_por_defecto_se_verifica_tesseract(monkeypatch, verificaciones, imagen):
    _tesseract(monkeypatch, DATOS)

    reconocer_palabras(imagen)

    assert verificaciones == ["spa"]


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_validar_timeout_rechaza_los_tiempos_invalidos(timeout):
    with pytest.raises(ValueError, match="timeout_s"):
        extractor.validar_timeout(timeout)


def test_validar_timeout_acepta_un_tiempo_positivo_y_fraccionario():
    extractor.validar_timeout(0.5)
