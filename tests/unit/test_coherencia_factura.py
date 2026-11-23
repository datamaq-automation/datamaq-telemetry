"""tests/unit/test_coherencia_factura.py — advertencias internas de coherencia de una factura EDELAP (Step 6.2).

Reglas R1 (total contra subtotales), R4 (demanda contra lectura x constante) y R5 (consumo contra lecturas). Los casos
parten de los tres fixtures `LINEAS_EDELAP_*` (texto literal de facturas reales de los períodos 2023-12, 2024-02 y
2024-11) y cambian un solo token. Las incoherencias solo se registran: no rechazan la extracción ni la alteran.
"""

import logging
import re

import pytest

from src.infrastructure.pdfplumber import coherencia_factura as modulo
from src.infrastructure.pdfplumber import extractor_factura_en_memoria as extractor
from src.infrastructure.pdfplumber.coherencia_factura import (
    Incoherencia,
    advertir_incoherencias,
    detectar_incoherencias,
)
from tests.unit.test_parser_factura_distribuidora import (
    LINEAS_EDELAP_202312,
    LINEAS_EDELAP_202402,
    LINEAS_EDELAP_202411,
    _variante,
)

TOTAL_202411 = 21031736.78
FACTURAS = pytest.mark.parametrize(
    ("lineas", "total"),
    [
        pytest.param(LINEAS_EDELAP_202411, TOTAL_202411, id="2024-11"),
        pytest.param(LINEAS_EDELAP_202312, 5208335.26, id="2023-12"),
        pytest.param(LINEAS_EDELAP_202402, 4325173.17, id="2024-02-con-filas-duplicadas"),
    ],
)


def _texto(lineas: list[str]) -> str:
    return "\n".join(lineas)


def _de(incoherencias: list[Incoherencia], regla: str) -> list[Incoherencia]:
    return [i for i in incoherencias if i.regla == regla]


# --- Las facturas reales cierran con las tres reglas ------------------------------------------------------------


@FACTURAS
def test_las_facturas_de_los_fixtures_no_tienen_incoherencias(lineas, total):
    assert detectar_incoherencias(_texto(lineas), total) == []


# --- R1: total contra subtotales --------------------------------------------------------------------------------


@pytest.mark.parametrize("diferencia", [0.0, 1.0, -1.0, 0.99, -0.99])
def test_r1_dentro_de_la_tolerancia_de_un_peso_no_advierte(diferencia):
    assert _de(detectar_incoherencias(_texto(LINEAS_EDELAP_202411), TOTAL_202411 + diferencia), "R1") == []


@pytest.mark.parametrize("diferencia", [1.01, -1.01, 10.0, -1000.0, 100000.0])
def test_r1_con_una_diferencia_mayor_a_un_peso_advierte(diferencia):
    resultado = detectar_incoherencias(_texto(LINEAS_EDELAP_202411), TOTAL_202411 + diferencia)

    assert resultado == [Incoherencia("R1", "total_a_pagar")]


@pytest.mark.parametrize(
    "linea_ausente", ["SUBTOTAL POR SERVICIO ELECTRICO", "SUBTOTAL IMPUESTOS", "SUBTOTAL CARGOS VARIOS EXENTOS"]
)
def test_r1_sin_alguna_de_las_tres_lineas_no_se_aplica(linea_ausente):
    lineas = [linea for linea in LINEAS_EDELAP_202411 if linea_ausente not in linea]
    assert len(lineas) == len(LINEAS_EDELAP_202411) - 1

    assert _de(detectar_incoherencias(_texto(lineas), TOTAL_202411 + 5000.0), "R1") == []


def test_r1_con_un_subtotal_mal_formado_no_se_aplica_y_no_lanza():
    lineas = _variante(LINEAS_EDELAP_202411, "SUBTOTAL IMPUESTOS 5.551.166,94", "SUBTOTAL IMPUESTOS 5.55.166,94")

    assert _de(detectar_incoherencias(_texto(lineas), TOTAL_202411 + 5000.0), "R1") == []


def test_r1_con_un_subtotal_leido_con_un_digito_distinto_advierte():
    """Un dígito mal leído en un subtotal también rompe la suma, aunque el total esté bien."""
    lineas = _variante(LINEAS_EDELAP_202411, "SUBTOTAL IMPUESTOS 5.551.166,94", "SUBTOTAL IMPUESTOS 5.551.176,94")

    assert detectar_incoherencias(_texto(lineas), TOTAL_202411) == [Incoherencia("R1", "total_a_pagar")]


# --- R4: demanda registrada contra lectura x constante ----------------------------------------------------------


def test_r4_con_la_demanda_cambiada_advierte_en_la_franja_correspondiente():
    lineas = _variante(LINEAS_EDELAP_202411, "605 583 1.800 1049 R", "605 583 1.800 1059 R")

    assert detectar_incoherencias(_texto(lineas), TOTAL_202411) == [Incoherencia("R4", "potencia_registrada_punta")]


@pytest.mark.parametrize(
    ("demanda", "advierte"),
    [(5, False), (6, False), (4, True), (7, True)],  # 5 x 1,100 = 5,5: tanto 5 como 6 son el redondeo del 5,5
)
def test_r4_acepta_el_redondeo_al_entero_mas_cercano_y_nada_mas(demanda, advierte):
    texto = f"241609298 Potencia punta 0 5 1.100 {demanda} R"

    assert bool(_de(detectar_incoherencias(texto, 0.0), "R4")) is advierte


@pytest.mark.parametrize(
    ("lectura", "demanda", "advierte"),
    [
        (4, 4, False),  # 4 x 1,100 = 4,4: diferencia de 0,4 (dentro de la tolerancia de 0,5)
        (4, 5, True),  # diferencia de 0,6: supera la tolerancia
        (6, 7, False),  # 6 x 1,100 = 6,6: diferencia de 0,4
        (6, 6, True),  # diferencia de 0,6: supera la tolerancia
    ],
)
def test_r4_una_diferencia_de_0_6_supera_la_tolerancia_de_0_5(lectura, demanda, advierte):
    texto = f"241609298 Potencia punta 0 {lectura} 1.100 {demanda} R"

    assert detectar_incoherencias(texto, 0.0) == ([Incoherencia("R4", "potencia_registrada_punta")] if advierte else [])


@pytest.mark.parametrize(
    "fila",
    [
        "241609298 Potencia punta 605 583 1.800 1059 E",  # marca distinta de R: no es una lectura real
        "241609298 Potencia punta 605 583 1059 R",  # falta la constante
        "241609298 Potencia punta 605 1059 R",  # faltan lecturas y constante
        "241609298 Potencia punta 605 583 1.8.0 1059 R",  # constante mal formada
        "241609298 Potencia punta 605 583 . 1059 R",
        "Potencia punta ver detalle R",
    ],
)
def test_r4_con_una_fila_incompleta_o_mal_formada_no_se_aplica(fila):
    assert detectar_incoherencias(fila, 0.0) == []


def test_r4_con_filas_duplicadas_por_cambio_de_medidor_verifica_cada_una():
    """2024-02: cada franja trae dos filas (el medidor nuevo y el viejo, con demanda 0); ambas cierran."""
    assert detectar_incoherencias(_texto(LINEAS_EDELAP_202402), 4325173.17) == []


def test_r4_con_una_sola_fila_duplicada_incorrecta_cuenta_solo_esa_fila():
    lineas = _variante(LINEAS_EDELAP_202402, "581 0 1.800 0 R", "581 0 1.800 9 R")

    assert detectar_incoherencias(_texto(lineas), 4325173.17) == [Incoherencia("R4", "potencia_registrada_punta", 1)]


def test_r4_cuenta_las_filas_que_no_cierran_de_una_misma_franja():
    texto = "Potencia resto 0 100 1.800 999 R\nPotencia resto 0 200 1.800 999 R\nPotencia resto 0 555 1.800 999 R"

    assert detectar_incoherencias(texto, 0.0) == [Incoherencia("R4", "potencia_registrada_resto", 2)]  # 555 x 1,8 = 999


# --- R5: consumo de energía contra lecturas ---------------------------------------------------------------------


def test_r5_con_el_consumo_activo_cambiado_advierte():
    lineas = _variante(LINEAS_EDELAP_202411, "132120 18.000 68310 R", "132120 18.000 68311 R")

    assert detectar_incoherencias(_texto(lineas), TOTAL_202411) == [Incoherencia("R5", "energia_activa_punta")]


def test_r5_con_el_consumo_reactivo_cambiado_advierte():
    lineas = _variante(LINEAS_EDELAP_202411, "138486 18.000 83304 R", "138486 18.000 83305 R")

    assert detectar_incoherencias(_texto(lineas), TOTAL_202411) == [Incoherencia("R5", "energia_reactiva_resto")]


def test_r5_con_una_lectura_cambiada_advierte():
    lineas = _variante(LINEAS_EDELAP_202312, "87106 91379 18.000 76914 R", "87106 91389 18.000 76914 R")

    assert detectar_incoherencias(_texto(lineas), 5208335.26) == [Incoherencia("R5", "energia_activa_punta")]


def test_r5_verifica_la_energia_reactiva_de_las_tres_franjas():
    """La reactiva no tiene otro cruce en el extractor: R5 es lo único que revisa sus consumos."""
    lineas = LINEAS_EDELAP_202411
    for viejo, nuevo in [
        ("18.000 29538 R", "18.000 29539 R"),
        ("18.000 83304 R", "18.000 83305 R"),
        ("18.000 23202 R", "18.000 23203 R"),
    ]:
        lineas = _variante(lineas, viejo, nuevo)

    assert {i.campo for i in detectar_incoherencias(_texto(lineas), TOTAL_202411)} == {
        "energia_reactiva_punta",
        "energia_reactiva_resto",
        "energia_reactiva_valle",
    }


def test_r5_con_una_fila_duplicada_incorrecta_cuenta_solo_esa_fila():
    lineas = _variante(LINEAS_EDELAP_202402, "95852 95852 18.000 0 R", "95852 95852 18.000 5 R")

    assert detectar_incoherencias(_texto(lineas), 4325173.17) == [Incoherencia("R5", "energia_activa_punta", 1)]


@pytest.mark.parametrize(
    "fila",
    [
        "241609298 Energia activa punta 128325 132120 18.000 68311 E",  # marca distinta de R
        "241609298 Energia activa punta 128325 132120 68311 R",  # falta la constante
        "241609298 Energia activa punta 132120 18.000 68311 R",  # falta una lectura
        "241609298 Energia activa punta 128325 132120 1.8.0 68311 R",  # constante mal formada
        "Energia activa punta 128325 132120 18.000 68311 R",  # sin número de medidor: no es una fila de lecturas
    ],
)
def test_r5_con_una_fila_incompleta_o_mal_formada_no_se_aplica(fila):
    assert detectar_incoherencias(fila, 0.0) == []


def test_r5_con_la_lectura_actual_menor_que_la_anterior_no_se_aplica():
    """Puede ser que el contador diera la vuelta: no hay evidencia para decidir si es un error."""
    fila = "241609298 Energia activa punta 999990 10 18.000 360 R"

    assert detectar_incoherencias(fila, 0.0) == []


def test_r5_con_el_consumo_cero_y_lecturas_iguales_cierra():
    fila = "241609298 Energia activa punta 95852 95852 18.000 0 R"

    assert detectar_incoherencias(fila, 0.0) == []


@pytest.mark.parametrize("tipo", ["activa", "reactiva"])
@pytest.mark.parametrize(
    ("actual", "consumo", "advierte"),
    [
        (4, 4, False),  # (4 - 0) x 1,100 = 4,4: diferencia de 0,4 (dentro de la tolerancia de 0,5)
        (4, 5, True),  # diferencia de 0,6: supera la tolerancia
        (6, 7, False),  # (6 - 0) x 1,100 = 6,6: diferencia de 0,4
        (6, 6, True),  # diferencia de 0,6: supera la tolerancia
    ],
)
def test_r5_una_diferencia_de_0_6_supera_la_tolerancia_de_0_5(tipo, actual, consumo, advierte):
    fila = f"241609298 Energia {tipo} resto 0 {actual} 1.100 {consumo} R"

    assert detectar_incoherencias(fila, 0.0) == ([Incoherencia("R5", f"energia_{tipo}_resto")] if advierte else [])


# --- Registro: advertencias sin datos de la factura -------------------------------------------------------------


def _mensajes(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == modulo.__name__]


def _texto_con_las_tres_incoherencias() -> str:
    lineas = _variante(LINEAS_EDELAP_202411, "605 583 1.800 1049 R", "605 583 1.800 1059 R")
    lineas = _variante(lineas, "132120 18.000 68310 R", "132120 18.000 68311 R")
    return _texto(lineas)


def test_advertir_registra_una_advertencia_por_incoherencia_con_regla_y_campo(caplog):
    with caplog.at_level(logging.WARNING, logger=modulo.__name__):
        advertir_incoherencias(_texto_con_las_tres_incoherencias(), TOTAL_202411 + 50.0)

    assert _mensajes(caplog) == [
        "Incoherencia en la factura: regla=R1 campo=total_a_pagar filas=1",
        "Incoherencia en la factura: regla=R4 campo=potencia_registrada_punta filas=1",
        "Incoherencia en la factura: regla=R5 campo=energia_activa_punta filas=1",
    ]
    assert all(r.levelno == logging.WARNING for r in caplog.records)


def test_los_mensajes_no_contienen_valores_de_la_factura(caplog):
    """Solo regla, campo y cantidad de filas: ni importes, ni lecturas, ni demandas, ni números de factura."""
    with caplog.at_level(logging.DEBUG):
        advertir_incoherencias(_texto_con_las_tres_incoherencias(), TOTAL_202411 + 50.0)

    mensajes = _mensajes(caplog)
    assert mensajes
    for mensaje in mensajes:
        sin_conteos = re.sub(r"regla=R\d|filas=\d+", "", mensaje)
        assert not re.search(r"\d", sin_conteos), mensaje
    for valor in ("21031786", "21.031.736", "1059", "1049", "68311", "68310", "0020-01988580", "800.000", "315810"):
        assert all(valor not in m for m in mensajes)


def test_una_factura_coherente_no_registra_nada(caplog):
    with caplog.at_level(logging.DEBUG):
        advertir_incoherencias(_texto(LINEAS_EDELAP_202411), TOTAL_202411)

    assert _mensajes(caplog) == []


def test_un_fallo_interno_no_se_propaga_ni_filtra_texto_de_la_factura(monkeypatch, caplog):
    def falla(texto, total):
        raise ValueError("texto secreto 0020-01988580")

    monkeypatch.setattr(modulo, "detectar_incoherencias", falla)

    with caplog.at_level(logging.WARNING, logger=modulo.__name__):
        advertir_incoherencias(_texto(LINEAS_EDELAP_202411), TOTAL_202411)

    (mensaje,) = _mensajes(caplog)
    assert re.fullmatch(
        r"No se pudo verificar la coherencia de la factura: error=ValueError "
        r"ubicacion=test_coherencia_factura\.py:falla:\d+",
        mensaje,
    )
    # Ni el mensaje de la excepción, ni la línea de código que la lanzó, ni datos de la factura.
    assert "secreto" not in mensaje and "0020" not in mensaje and "raise" not in mensaje


def test_un_fallo_dentro_del_verificador_registra_tipo_y_ubicacion_sin_el_mensaje(caplog):
    """Una entrada que rompe al propio verificador (aquí, un texto que no es `str`) no se propaga y se ubica."""
    with caplog.at_level(logging.WARNING, logger=modulo.__name__):
        advertir_incoherencias(None, 1.0)  # type: ignore[arg-type]

    (mensaje,) = _mensajes(caplog)
    assert re.fullmatch(
        r"No se pudo verificar la coherencia de la factura: error=TypeError "
        r"ubicacion=coherencia_factura\.py:_incoherencia_total:\d+",
        mensaje,
    )
    assert "NoneType" not in mensaje and "expected" not in mensaje  # el mensaje del TypeError no se registra


def test_la_ubicacion_del_fallo_es_solo_el_nombre_del_archivo_la_funcion_y_la_linea():
    try:
        raise KeyError("clave secreta 0020-01988580")
    except KeyError as e:
        ubicacion = modulo._ubicacion_del_fallo(e)

    archivo, funcion, linea = ubicacion.split(":")
    assert (archivo, funcion) == (
        "test_coherencia_factura.py",
        "test_la_ubicacion_del_fallo_es_solo_el_nombre_del_archivo_la_funcion_y_la_linea",
    )
    assert linea.isdigit()
    assert "/" not in ubicacion and "\\" not in ubicacion  # sin rutas del servidor
    assert "secreta" not in ubicacion


def test_una_excepcion_que_nunca_se_lanzo_no_tiene_ubicacion_y_no_rompe_el_registro():
    assert modulo._ubicacion_del_fallo(ValueError("sin traceback")) == "desconocida"


# --- Integración con el extractor: nunca bloquean ni alteran lo extraído ----------------------------------------


def _extraer(monkeypatch, texto: str):
    monkeypatch.setattr(extractor, "_extraer_texto_desde_bytes", lambda contenido: texto)
    return extractor.ExtractorFacturaEnMemoria().extraer(b"PDF simulado")


def _reemplazar_todo(lineas: list[str], viejo: str, nuevo: str) -> list[str]:
    assert any(viejo in linea for linea in lineas)
    return [linea.replace(viejo, nuevo) for linea in lineas]


def test_una_factura_coherente_se_extrae_sin_advertencias(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger=modulo.__name__):
        resultado = _extraer(monkeypatch, _texto(LINEAS_EDELAP_202411))

    assert resultado.total_a_pagar_ars == TOTAL_202411
    assert resultado.potencia_registrada_punta_kw == 1049.0
    assert _mensajes(caplog) == []


def test_un_total_incoherente_se_extrae_tal_cual_y_se_registra_r1(monkeypatch, caplog):
    lineas = _reemplazar_todo(LINEAS_EDELAP_202411, "21.031.736,78", "21.031.836,78")  # 100 pesos de más

    with caplog.at_level(logging.WARNING, logger=modulo.__name__):
        resultado = _extraer(monkeypatch, _texto(lineas))

    assert resultado.total_a_pagar_ars == 21031836.78  # no se corrige
    assert _mensajes(caplog) == ["Incoherencia en la factura: regla=R1 campo=total_a_pagar filas=1"]


def test_una_demanda_incoherente_se_extrae_tal_cual_y_se_registra_r4(monkeypatch, caplog):
    lineas = _variante(LINEAS_EDELAP_202411, "605 583 1.800 1049 R", "605 583 1.800 1059 R")

    with caplog.at_level(logging.WARNING, logger=modulo.__name__):
        resultado = _extraer(monkeypatch, _texto(lineas))

    assert resultado.potencia_registrada_punta_kw == 1059.0
    assert _mensajes(caplog) == ["Incoherencia en la factura: regla=R4 campo=potencia_registrada_punta filas=1"]


def test_un_consumo_reactivo_incoherente_se_extrae_tal_cual_y_se_registra_r5(monkeypatch, caplog):
    lineas = _variante(LINEAS_EDELAP_202411, "138486 18.000 83304 R", "138486 18.000 83305 R")

    with caplog.at_level(logging.WARNING, logger=modulo.__name__):
        resultado = _extraer(monkeypatch, _texto(lineas))

    assert resultado.energia_registrada_reactiva_resto_kvarh == 83305.0
    assert _mensajes(caplog) == ["Incoherencia en la factura: regla=R5 campo=energia_reactiva_resto filas=1"]


def test_las_advertencias_no_cambian_el_resultado_de_la_extraccion(monkeypatch):
    lineas = _variante(LINEAS_EDELAP_202411, "605 583 1.800 1049 R", "605 583 1.800 1059 R")
    texto = _texto(_reemplazar_todo(lineas, "21.031.736,78", "21.031.836,78"))

    con_advertencias = _extraer(monkeypatch, texto)
    monkeypatch.setattr(extractor, "advertir_incoherencias", lambda texto, total: None)
    sin_advertencias = _extraer(monkeypatch, texto)

    assert con_advertencias == sin_advertencias


def test_un_fallo_del_verificador_de_coherencia_no_rompe_la_extraccion(monkeypatch):
    def falla(texto, total):
        raise RuntimeError("fallo inesperado")

    monkeypatch.setattr(modulo, "detectar_incoherencias", falla)

    resultado = _extraer(monkeypatch, _texto(LINEAS_EDELAP_202411))

    assert resultado.total_a_pagar_ars == TOTAL_202411


def test_las_advertencias_se_registran_despues_de_construir_el_dto(monkeypatch):
    orden: list[str] = []
    dto_original = extractor.FacturaParseadaDTO

    def dto_espiado(**campos):
        orden.append("dto")
        return dto_original(**campos)

    monkeypatch.setattr(extractor, "FacturaParseadaDTO", dto_espiado)
    monkeypatch.setattr(extractor, "advertir_incoherencias", lambda texto, total: orden.append("advertencias"))

    _extraer(monkeypatch, _texto(LINEAS_EDELAP_202411))

    assert orden == ["dto", "advertencias"]


def test_si_falla_la_construccion_del_dto_no_se_registra_ninguna_advertencia(monkeypatch, caplog):
    """La extracción que no se completa no deja advertencias: se registran solo para una extracción ya construida."""
    lineas = _variante(LINEAS_EDELAP_202411, "605 583 1.800 1049 R", "605 583 1.800 1059 R")  # R4 advertiría

    def dto_roto(**campos):
        raise RuntimeError("DTO roto")

    monkeypatch.setattr(extractor, "FacturaParseadaDTO", dto_roto)

    with caplog.at_level(logging.WARNING, logger=modulo.__name__), pytest.raises(RuntimeError, match="DTO roto"):
        _extraer(monkeypatch, _texto(lineas))

    assert _mensajes(caplog) == []


def test_las_facturas_incoherentes_no_se_rechazan_aunque_las_tres_reglas_fallen(monkeypatch, caplog):
    lineas = _variante(LINEAS_EDELAP_202411, "605 583 1.800 1049 R", "605 583 1.800 1059 R")
    lineas = _variante(lineas, "138486 18.000 83304 R", "138486 18.000 83305 R")
    lineas = _reemplazar_todo(lineas, "21.031.736,78", "21.031.836,78")

    with caplog.at_level(logging.WARNING, logger=modulo.__name__):
        resultado = _extraer(monkeypatch, _texto(lineas))

    assert resultado.distribuidora == "EDELAP"
    assert {m.split("regla=")[1].split()[0] for m in _mensajes(caplog)} == {"R1", "R4", "R5"}
