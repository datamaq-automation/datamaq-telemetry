"""tests/unit/test_formatos_numericos_factura.py — conversiones y validaciones de formato de los campos de la factura.

Cubre las funciones que convierten el texto extraído (por pdfplumber o por OCR) en números, el período, los días y el
número de factura. Un valor mal formado no se "adivina": lanza `FacturaDistribuidoraIlegibleError`, el error de dominio
que el router ya traduce a 422, y nunca un `ValueError` sin traducir. Todos los datos son sintéticos.
"""

import pytest

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.pdfplumber.formatos_factura import (
    _dias_facturados,
    _numero_ar,
    _numero_coma,
    _numero_entero,
    _numero_factura,
    _numero_kw,
    _periodo,
)

# --- _numero_ar: importes en $ con formato argentino ------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("21.031.736,78", 21031736.78),  # el total del fixture de la factura 2024-11
        ("5.208.335,26", 5208335.26),
        ("1.500.000,50", 1500000.50),
        ("1.332.048", 1332048.0),  # entero con separador de miles, sin decimales
        ("1.000", 1000.0),  # el límite del grupo de miles: tres dígitos exactos
        ("999,99", 999.99),
        ("0,50", 0.5),
        ("0", 0.0),
        ("5,84", 5.84),
        ("1234,56", 1234.56),  # sin separador de miles
        ("  1.234,56  ", 1234.56),  # los blancos de los bordes no cuentan
    ],
)
def test_numero_ar_acepta_los_formatos_validos(texto, esperado):
    assert _numero_ar(texto) == pytest.approx(esperado)


@pytest.mark.parametrize(
    "texto",
    [
        "",
        " ",
        ".",
        ",",
        "1.2.3",
        "1.23.456,78",  # miles mal agrupados: quitar los puntos a ciegas daría otro importe
        "12.34",
        "1.2345",
        "1234.567,89",
        "1.234,",
        ",50",
        "1,2,3",
        "1.234,56,7",
        "1.234.56",
        "-1.234,56",
        "1 234,56",
        "1e5",
        "inf",
        "nan",
        "abc",
        "١٢٣",  # dígitos no ASCII
        "9" * 400,  # no cabe en un float
    ],
)
def test_numero_ar_rechaza_los_formatos_malformados_con_el_error_de_dominio(texto):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="formato inválido"):
        _numero_ar(texto)


# --- _numero_coma: cantidades con coma decimal, sin miles -------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"), [("353,610", 353.61), ("0,5", 0.5), ("12", 12.0), ("1,089", 1.089), (" 0,72 ", 0.72)]
)
def test_numero_coma_acepta_los_formatos_validos(texto, esperado):
    assert _numero_coma(texto) == pytest.approx(esperado)


@pytest.mark.parametrize("texto", ["", ",", ",5", ".5", "1.353,610", "1,2,3", "1e3", "-1,5", "353,", "abc"])
def test_numero_coma_rechaza_los_formatos_malformados_con_el_error_de_dominio(texto):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="formato inválido"):
        _numero_coma(texto)


# --- _numero_kw: magnitudes con punto decimal -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [("800.000", 800.0), ("850.000", 850.0), ("500.000", 500.0), ("450", 450.0), ("0.000", 0.0), ("12.5", 12.5)],
)
def test_numero_kw_acepta_los_formatos_validos(texto, esperado):
    assert _numero_kw(texto) == pytest.approx(esperado)


@pytest.mark.parametrize("texto", ["", ".", "1.2.3", "800.", ".5", "800,000", "-1", "1e3", "inf", "abc", "9" * 400])
def test_numero_kw_rechaza_los_formatos_malformados_con_el_error_de_dominio(texto):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="formato inválido"):
        _numero_kw(texto)


# --- _numero_entero: demanda registrada y lecturas de energía ---------------------------------------------------


@pytest.mark.parametrize(("texto", "esperado"), [("0", 0.0), ("1049", 1049.0), ("315810", 315810.0), (" 750 ", 750.0)])
def test_numero_entero_acepta_los_enteros_sin_signo(texto, esperado):
    assert _numero_entero(texto) == esperado


@pytest.mark.parametrize("texto", ["", " ", "1.0", "1,0", "-1", "+1", "1e3", "abc", "١٢", "9" * 400])
def test_numero_entero_rechaza_lo_que_no_es_un_entero_sin_signo(texto):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="formato inválido"):
        _numero_entero(texto)


# --- _periodo ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("anio", "mes", "esperado"),
    [("2024", "11", "2024-11"), ("2023", "12", "2023-12"), ("2024", "01", "2024-01"), ("2024", "02", "2024-02")],
)
def test_periodo_acepta_los_meses_de_01_a_12(anio, mes, esperado):
    assert _periodo(anio, mes) == esperado


@pytest.mark.parametrize("mes", ["00", "13", "19", "99", "1", "001", "", "ab", " 1"])
def test_periodo_rechaza_los_meses_fuera_de_01_a_12(mes):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="mes inválido"):
        _periodo("2024", mes)


def test_periodo_no_acota_el_anio():
    """No hay una regla de año respaldada por el proyecto (el verificador del histórico solo exige `AAAA-MM`)."""
    assert _periodo("1999", "05") == "1999-05"
    assert _periodo("2099", "05") == "2099-05"


# --- _dias_facturados -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"), [("1", 1), ("28", 28), ("29", 29), ("30", 30), ("31", 31), (" 30 ", 30)]
)
def test_dias_facturados_acepta_enteros_de_al_menos_1(texto, esperado):
    assert _dias_facturados(texto) == esperado


@pytest.mark.parametrize("texto", ["0", "00", "", "-1", "1.5", "treinta", "٣٠"])
def test_dias_facturados_rechaza_cero_y_lo_que_no_es_un_entero(texto):
    with pytest.raises(FacturaDistribuidoraIlegibleError):
        _dias_facturados(texto)


def test_dias_facturados_con_miles_de_digitos_no_lanza_un_value_error_sin_traducir():
    """`int()` falla con más de 4300 dígitos: se traduce al error de dominio."""
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="formato inválido"):
        _dias_facturados("9" * 5000)


# --- _numero_factura --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("texto", ["0020-01988580", "0020-01719216", "123456-1", "123456", "1-2-3", " 123456-1 "])
def test_numero_factura_acepta_grupos_de_digitos_unidos_por_guiones(texto):
    assert _numero_factura(texto) == texto.strip()


@pytest.mark.parametrize(
    "texto", ["", "-", "--", "0020-", "-0020", "0020--01988580", "ABC-123", "12 34", "0020_01988580"]
)
def test_numero_factura_rechaza_lo_que_no_son_grupos_de_digitos_con_guiones(texto):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="formato inválido"):
        _numero_factura(texto)


# --- los mensajes no filtran el valor leído ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("funcion", "valor"),
    [
        (_numero_ar, "1.23.456,78"),
        (_numero_coma, "9,9,9"),
        (_numero_kw, "7.7.7"),
        (_numero_entero, "5x5x5"),
        (_numero_factura, "0020--0420"),
        (_dias_facturados, "3x3"),
    ],
)
def test_los_mensajes_de_error_no_incluyen_el_valor_leido(funcion, valor):
    """El valor puede venir del OCR y tener datos privados: el mensaje describe el problema, no lo repite."""
    with pytest.raises(FacturaDistribuidoraIlegibleError) as excepcion:
        funcion(valor)

    assert valor not in str(excepcion.value)


def test_el_mensaje_nombra_el_campo_cuando_se_lo_informa():
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Potencia contratada punta"):
        _numero_kw("1.2.3", "Potencia contratada punta")
