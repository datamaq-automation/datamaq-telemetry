"""Tests para tests/unit/test_cammesa_helpers.py."""

import pytest

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.pdfplumber.cammesa_helpers import (
    _numero_ar,
    _numero_coma,
    extraer_datos_principales_cammesa,
    extraer_desglose_cammesa,
)


def _palabra(texto: str, x0: float, top: float) -> dict[str, str | float]:
    return {"text": texto, "x0": x0, "top": top}


def test_convierte_formatos_numericos_argentinos():
    assert _numero_ar("21.031.736,78") == pytest.approx(21031736.78)
    assert _numero_ar("1.332.048") == pytest.approx(1332048)
    assert _numero_coma("353,610") == pytest.approx(353.61)


def test_extrae_datos_principales_cammesa():
    palabras = [
        _palabra("Periodo", 10, 10),
        _palabra("01/01/2024", 100, 10),
        _palabra("31/01/2024", 200, 10),
        _palabra("Demandada", 10, 30),
        _palabra("1234,567", 200, 30),
        _palabra("DEMANDADA", 10, 50),
        _palabra("SUBTOTAL", 100, 50),
        _palabra("1.234.567,89", 300, 50),
        _palabra("2024-12345678", 400, 10),
    ]

    assert extraer_datos_principales_cammesa(palabras, "factura.pdf") == (
        "2024-01",
        1234567,
        1234567.89,
        "2024-12345678",
    )


def test_extrae_desglose_cammesa_y_suma_cargos_intermedios():
    palabras = [
        _palabra("Potencia", 10, 10),
        _palabra("Cargos", 100, 10),
        _palabra("1,23", 200, 10),
        _palabra("POTENCIA", 10, 20),
        _palabra("SUBTOTAL", 100, 20),
        _palabra("1.234,56", 500, 20),
        _palabra("MEM", 10, 30),
        _palabra("ADICIONALES", 100, 30),
        _palabra("100,00", 500, 30),
        _palabra("50,00", 500, 35),
        _palabra("TRANSPORTE", 10, 40),
        _palabra("SUBTOTAL", 100, 40),
        _palabra("200,00", 500, 40),
        _palabra("SUBTOTAL", 10, 50),
        _palabra("1.500,00", 500, 50),
        _palabra("100,00", 500, 70),
        _palabra("TOTAL", 10, 90),
        _palabra("1.600,00", 600, 90),
    ]

    assert extraer_desglose_cammesa(palabras) == (
        1230,
        1234.56,
        100,
        200,
        50,
        1500,
        1600,
        100,
    )


def test_requiere_etiquetas_principales_cammesa():
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="etiquetas obligatorias"):
        extraer_datos_principales_cammesa([], "factura.pdf")


def test_requiere_importe_total_cammesa():
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="importe total"):
        extraer_desglose_cammesa([])


@pytest.mark.parametrize(
    ("convertir", "texto"),
    [
        (_numero_ar, "12.34,56"),
        (_numero_coma, "12,34,56"),
    ],
)
def test_rechaza_formatos_numericos_invalidos(convertir, texto):
    with pytest.raises(FacturaDistribuidoraIlegibleError):
        convertir(texto)
