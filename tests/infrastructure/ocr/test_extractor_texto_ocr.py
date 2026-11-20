"""tests/infrastructure/ocr/test_extractor_texto_ocr.py — Tests de la regla de fallback al OCR."""

import pytest

from src.infrastructure.ocr.extractor_texto_ocr import MIN_CARACTERES_TEXTO_NATIVO, texto_nativo_es_insuficiente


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
