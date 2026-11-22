"""tests/unit/test_localizador_regiones.py — Localización de la región vecina a la etiqueta de un campo.

Usa palabras y cajas ARTIFICIALES: no ejecuta Tesseract ni abre imágenes. Todas las cuentas salen a mano.
"""

from dataclasses import FrozenInstanceError

import pytest

from src.infrastructure.ocr.localizador_regiones import (
    ConfiguracionCampo,
    Direccion,
    Ocurrencia,
)


@pytest.mark.parametrize(
    "parametros",
    [
        {"nombre": " "},
        {"etiquetas": ()},
        {"etiquetas": ("",)},
        {"etiquetas": ("...",)},
        {"largo_en_alturas": 0},
        {"largo_en_alturas": -1},
        {"largo_en_alturas": float("inf")},
        {"largo_en_alturas": float("nan")},
        {"separacion_en_alturas": -0.1},
        {"margen_en_alturas": -0.1},
        {"confianza_minima_etiqueta": -1},
        {"confianza_minima_etiqueta": 101},
    ],
)
def test_una_configuracion_invalida_se_rechaza(parametros):
    base = {"nombre": "total", "etiquetas": ("total",), "direccion": Direccion.DERECHA, "largo_en_alturas": 5}

    with pytest.raises(ValueError):
        ConfiguracionCampo(**(base | parametros))


BASE_VALIDA = {"nombre": "total", "etiquetas": ("total",), "direccion": Direccion.DERECHA, "largo_en_alturas": 5}


@pytest.mark.parametrize(
    "etiquetas",
    ["total", "total a pagar", b"total"],
    ids=["texto_de_una_palabra", "texto_de_varias_palabras", "bytes"],
)
def test_las_etiquetas_como_un_unico_texto_se_rechazan(etiquetas):
    # Es el error típico de escribir ("total") en lugar de ("total",): leído como secuencia daría una etiqueta por letra.
    with pytest.raises(ValueError, match="etiquetas debe ser una tupla o lista"):
        ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": etiquetas}))


@pytest.mark.parametrize(
    "etiquetas", [None, 5, {"total"}, {"total": 1}], ids=["none", "numero", "conjunto", "diccionario"]
)
def test_las_etiquetas_que_no_son_tupla_ni_lista_se_rechazan(etiquetas):
    with pytest.raises(ValueError, match="etiquetas debe ser una tupla o lista"):
        ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": etiquetas}))


@pytest.mark.parametrize("etiquetas", [("total", 5), (None,), ("total", b"neto")], ids=["numero", "none", "bytes"])
def test_las_etiquetas_con_elementos_que_no_son_texto_se_rechazan(etiquetas):
    with pytest.raises(ValueError, match="deben ser textos"):
        ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": etiquetas}))


@pytest.mark.parametrize("direccion", ["derecha", "DERECHA", None, 1, Ocurrencia.UNICA], ids=repr)
def test_la_direccion_debe_ser_un_valor_de_direccion(direccion):
    with pytest.raises(ValueError, match="direccion debe ser un valor de Direccion"):
        ConfiguracionCampo(**(BASE_VALIDA | {"direccion": direccion}))


@pytest.mark.parametrize("ocurrencia", ["unica", "primera", None, 0, Direccion.DERECHA], ids=repr)
def test_la_ocurrencia_debe_ser_un_valor_de_ocurrencia(ocurrencia):
    with pytest.raises(ValueError, match="ocurrencia debe ser un valor de Ocurrencia"):
        ConfiguracionCampo(**(BASE_VALIDA | {"ocurrencia": ocurrencia}))


@pytest.mark.parametrize("nombre", [None, 5, b"total"], ids=["none", "numero", "bytes"])
def test_el_nombre_debe_ser_un_texto(nombre):
    with pytest.raises(ValueError, match="nombre debe ser un texto"):
        ConfiguracionCampo(**(BASE_VALIDA | {"nombre": nombre}))


@pytest.mark.parametrize(
    "parametro", ["largo_en_alturas", "separacion_en_alturas", "margen_en_alturas", "confianza_minima_etiqueta"]
)
@pytest.mark.parametrize("valor", ["5", None, True, [5]], ids=["texto", "none", "booleano", "lista"])
def test_los_parametros_numericos_deben_ser_numeros(parametro, valor):
    with pytest.raises(ValueError, match=f"{parametro} debe ser un número"):
        ConfiguracionCampo(**(BASE_VALIDA | {parametro: valor}))


def test_una_configuracion_valida_se_acepta_con_etiquetas_en_tupla_o_en_lista():
    en_tupla = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ("total a pagar", "importe total")}))
    en_lista = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["total a pagar", "importe total"]}))

    assert en_tupla.frases_normalizadas() == en_lista.frases_normalizadas()
    assert en_tupla.frases_normalizadas() == (("total", "a", "pagar"), ("importe", "total"))


@pytest.mark.parametrize("direccion", list(Direccion))
@pytest.mark.parametrize("ocurrencia", list(Ocurrencia))
def test_se_aceptan_todos_los_valores_de_los_enums(direccion, ocurrencia):
    campo = ConfiguracionCampo(**(BASE_VALIDA | {"direccion": direccion, "ocurrencia": ocurrencia}))

    assert (campo.direccion, campo.ocurrencia) == (direccion, ocurrencia)


def test_se_aceptan_numeros_enteros_y_decimales_y_los_valores_por_defecto():
    entero = ConfiguracionCampo(**(BASE_VALIDA | {"largo_en_alturas": 5, "separacion_en_alturas": 0}))
    decimal = ConfiguracionCampo(**(BASE_VALIDA | {"largo_en_alturas": 5.5, "confianza_minima_etiqueta": 60}))
    por_defecto = ConfiguracionCampo(**BASE_VALIDA)

    assert (entero.largo_en_alturas, entero.separacion_en_alturas) == (5, 0)
    assert (decimal.largo_en_alturas, decimal.confianza_minima_etiqueta) == (5.5, 60)
    assert (por_defecto.ocurrencia, por_defecto.separacion_en_alturas) == (Ocurrencia.UNICA, 0.5)


@pytest.mark.parametrize("parametro", ["largo_en_alturas", "separacion_en_alturas", "margen_en_alturas"])
def test_un_entero_demasiado_grande_para_un_float_se_rechaza_con_value_error(parametro):
    with pytest.raises(ValueError, match="finito"):
        ConfiguracionCampo(**(BASE_VALIDA | {parametro: 10**400}))


def test_las_etiquetas_pasadas_como_lista_se_guardan_como_tupla():
    campo = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["total a pagar", "importe total"]}))

    assert isinstance(campo.etiquetas, tuple)
    assert campo.etiquetas == ("total a pagar", "importe total")


def test_las_etiquetas_pasadas_como_tupla_se_conservan():
    campo = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ("total a pagar", "importe total")}))

    assert campo.etiquetas == ("total a pagar", "importe total")


def test_no_se_puede_modificar_la_coleccion_de_etiquetas_de_una_configuracion():
    campo = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["total"]}))

    with pytest.raises(AttributeError):
        campo.etiquetas.append("otra")  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        campo.etiquetas[0] = "otra"  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        campo.etiquetas = ("otra",)  # type: ignore[misc]

    assert campo.etiquetas == ("total",)


def test_la_configuracion_es_hashable_aunque_se_haya_creado_con_una_lista():
    con_lista = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["total", "importe total"]}))
    con_tupla = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ("total", "importe total")}))

    assert hash(con_lista) == hash(con_tupla)
    assert con_lista == con_tupla
    assert {con_lista: "valor"}[con_tupla] == "valor"
    assert len({con_lista, con_tupla}) == 1


def test_dos_configuraciones_con_distintas_etiquetas_no_son_iguales():
    uno = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["total"]}))
    otro = ConfiguracionCampo(**(BASE_VALIDA | {"etiquetas": ["importe"]}))

    assert uno != otro
    assert len({uno, otro}) == 2
