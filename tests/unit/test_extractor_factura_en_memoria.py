# tests/unit/test_extractor_factura_en_memoria.py
from types import SimpleNamespace

import pytest

from src.domain.telemetria.exceptions import (
    FacturaDistribuidoraIlegibleError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
)
from src.infrastructure.ocr.extractor_texto_ocr import ResultadoOcr
from src.infrastructure.pdfplumber import extractor_factura_en_memoria as modulo
from tests.unit.test_parser_factura_distribuidora import LINEAS_EDELAP_202411

# Textos de al menos 50 caracteres: con menos, el extractor los trataría como texto nativo insuficiente y
# recurriría al OCR, que no es lo que estos tests quieren probar.
TEXTO_EDENOR = "FACTURA EDENOR " * 4
TEXTO_EDELAP_SIN_CAMPOS = "FACTURA EDELAP " * 4

# DATOS SINTÉTICOS: no es una factura real. Las filas de potencia son coherentes entre sí (demanda = lectura x constante):
# la fila punta conserva la fila real de 2024-11 (583 x 1,800 = 1049,4, que se imprime 1049) y las de resto y valle usan
# la constante 1,000 para que sus demandas de prueba (800 y 750) sigan cerrando con la lectura.
TEXTO_FACTURA_EDELAP = """
    Período:
    202411 Nº de factura
    Transporte Punta: 500.000 Transporte Fuera Punta: 450.000
    Potencia punta 605 583 1.800 1049 R
    Potencia resto 605 800 1.000 800 R
    Potencia valle 605 750 1.000 750 R
    Nº de factura: 123456-1
    Tipo de tarifa: T3
    Días: 30
    Vencimientos Recargo
    1º 10/12/2024 21.031.736,78
    """

ENERGIA_SIMULADA = SimpleNamespace(
    total_kwh=150000.0,
    reactiva_punta_kvarh=12000.0,
    reactiva_resto_kvarh=8000.0,
    reactiva_valle_kvarh=5000.0,
)


class OcrSimulado:
    """Función OCR falsa que registra sus llamadas y devuelve un texto o lanza una excepción."""

    def __init__(self, texto: str = "", error: Exception | None = None, confianza_media: float | None = None) -> None:
        self.texto = texto
        self.error = error
        self.confianza_media = confianza_media
        self.llamadas: list[bytes] = []

    def __call__(self, contenido_pdf: bytes) -> str | ResultadoOcr:
        self.llamadas.append(contenido_pdf)
        if self.error is not None:
            raise self.error
        if self.confianza_media is not None:
            return ResultadoOcr(self.texto, self.confianza_media)
        return self.texto


def _simular_texto_nativo(monkeypatch, texto: str) -> None:
    monkeypatch.setattr(modulo, "_extraer_texto_desde_bytes", lambda contenido: texto)


def _simular_edelap(monkeypatch) -> None:
    monkeypatch.setattr(modulo, "_normalizar_distribuidora", lambda texto: "EDELAP")
    monkeypatch.setattr(modulo, "_energia_registrada", lambda texto, referencia: ENERGIA_SIMULADA)


def _verificar_factura_edelap(resultado) -> None:
    assert resultado.distribuidora == "EDELAP"
    assert resultado.periodo == "2024-11"
    assert resultado.numero_factura == "123456-1"
    assert resultado.dias_facturados == 30

    assert resultado.potencia_contratada_punta_kw == 500.0
    assert resultado.potencia_contratada_fuera_punta_kw == 450.0
    assert resultado.potencia_registrada_punta_kw == 1049.0
    assert resultado.potencia_registrada_fuera_punta_kw == 800.0

    assert resultado.energia_registrada_activa_kwh == 150000.0
    assert resultado.energia_registrada_reactiva_punta_kvarh == 12000.0
    assert resultado.energia_registrada_reactiva_resto_kvarh == 8000.0
    assert resultado.energia_registrada_reactiva_valle_kvarh == 5000.0

    # La energía registrada no debe confundirse con la facturada.
    assert resultado.energia_activa_kwh is None
    assert resultado.energia_reactiva_inductiva_kvarh is None
    assert resultado.energia_reactiva_capacitiva_kvarh is None

    assert resultado.total_a_pagar_ars == 21031736.78


def test_rechaza_pdf_vacio():
    extractor = modulo.ExtractorFacturaEnMemoria()

    with pytest.raises(FacturaDistribuidoraIlegibleError):
        extractor.extraer(b"")


def test_rechaza_distribuidora_no_soportada(monkeypatch):
    _simular_texto_nativo(monkeypatch, TEXTO_EDENOR)
    monkeypatch.setattr(modulo, "_normalizar_distribuidora", lambda texto: "EDENOR")

    extractor = modulo.ExtractorFacturaEnMemoria()

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="no soportada"):
        extractor.extraer(b"PDF simulado")


def test_rechaza_factura_edelap_sin_campos_obligatorios(monkeypatch):
    _simular_texto_nativo(monkeypatch, TEXTO_EDELAP_SIN_CAMPOS)
    monkeypatch.setattr(modulo, "_normalizar_distribuidora", lambda texto: "EDELAP")

    extractor = modulo.ExtractorFacturaEnMemoria()

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="período"):
        extractor.extraer(b"PDF simulado")


def test_extrae_factura_edelap_y_separa_energia_registrada(monkeypatch):
    _simular_texto_nativo(monkeypatch, TEXTO_FACTURA_EDELAP)
    _simular_edelap(monkeypatch)

    extractor = modulo.ExtractorFacturaEnMemoria()
    resultado = extractor.extraer(b"PDF simulado")

    _verificar_factura_edelap(resultado)
    assert resultado.confianza_media_ocr is None


def test_extrae_identificadores_importes_exceso_y_factor_de_potencia_del_fixture_real(monkeypatch):
    texto = "\n".join(LINEAS_EDELAP_202411)
    monkeypatch.setattr(modulo, "_extraer_texto_desde_bytes", lambda contenido: texto)

    resultado = modulo.ExtractorFacturaEnMemoria().extraer(b"PDF real simulado por fixture")

    assert resultado.titular_suministro == "COOP UNION PAPELERA PLATENSE LIMITADA"
    assert resultado.numero_suministro == "0-3512065-01"
    assert resultado.numero_cesp == "35489005515808"
    assert resultado.importe_potencia_ars == pytest.approx(13666250.37)
    assert resultado.importe_neto_ars == pytest.approx(15419479.84)
    assert resultado.importe_impuestos_ars == pytest.approx(5612256.94)
    assert resultado.recargo_exceso_potencia_ars == pytest.approx(2405080.17 + 1774760.73)
    assert resultado.cos_phi == pytest.approx(315810 / (315810**2 + (29538 + 83304 + 23202) ** 2) ** 0.5)


# --- Fallback OCR -----------------------------------------------------------------------------------------------


def test_con_texto_nativo_suficiente_no_se_usa_el_ocr(monkeypatch):
    _simular_texto_nativo(monkeypatch, TEXTO_FACTURA_EDELAP)
    _simular_edelap(monkeypatch)
    ocr = OcrSimulado(texto="NO DEBE USARSE")

    resultado = modulo.ExtractorFacturaEnMemoria(extraer_texto_ocr=ocr).extraer(b"PDF simulado")

    _verificar_factura_edelap(resultado)
    assert resultado.metodo_extraccion == "texto_nativo"
    assert ocr.llamadas == []


def test_con_texto_nativo_de_exactamente_50_caracteres_no_se_usa_el_ocr(monkeypatch):
    _simular_texto_nativo(monkeypatch, "x" * 50)
    ocr = OcrSimulado(texto="NO DEBE USARSE")

    with pytest.raises(FacturaDistribuidoraIlegibleError):  # no es una factura EDELAP, pero no recurre al OCR
        modulo.ExtractorFacturaEnMemoria(extraer_texto_ocr=ocr).extraer(b"PDF simulado")

    assert ocr.llamadas == []


@pytest.mark.parametrize("texto_nativo", ["", "  \n ", "x" * 49], ids=["vacio", "solo_blancos", "49_caracteres"])
def test_con_texto_nativo_insuficiente_se_usa_el_ocr_y_su_texto_alimenta_el_parser(monkeypatch, texto_nativo):
    _simular_texto_nativo(monkeypatch, texto_nativo)
    _simular_edelap(monkeypatch)
    ocr = OcrSimulado(texto=TEXTO_FACTURA_EDELAP)

    resultado = modulo.ExtractorFacturaEnMemoria(extraer_texto_ocr=ocr).extraer(b"PDF escaneado")

    _verificar_factura_edelap(resultado)
    assert resultado.metodo_extraccion == "ocr"
    assert resultado.confianza_media_ocr is None
    assert ocr.llamadas == [b"PDF escaneado"]


def test_con_ocr_detallado_se_propaga_la_confianza_media(monkeypatch):
    _simular_texto_nativo(monkeypatch, "")
    _simular_edelap(monkeypatch)
    ocr = OcrSimulado(texto=TEXTO_FACTURA_EDELAP, confianza_media=87.5)

    resultado = modulo.ExtractorFacturaEnMemoria(extraer_texto_ocr=ocr).extraer(b"PDF escaneado")

    _verificar_factura_edelap(resultado)
    assert resultado.metodo_extraccion == "ocr"
    assert resultado.confianza_media_ocr == 87.5


def test_con_procesador_clasificado_se_conserva_texto_nativo_si_no_hay_paginas_escaneadas(monkeypatch):
    _simular_texto_nativo(monkeypatch, TEXTO_FACTURA_EDELAP)
    _simular_edelap(monkeypatch)

    resultado = modulo.ExtractorFacturaEnMemoria(extraer_documento_ocr=lambda contenido: None).extraer(b"PDF nativo")

    _verificar_factura_edelap(resultado)
    assert resultado.metodo_extraccion == "texto_nativo"
    assert resultado.confianza_media_ocr is None


def test_con_procesador_clasificado_se_propaga_texto_y_confianza_ocr(monkeypatch):
    _simular_texto_nativo(monkeypatch, "texto nativo breve")
    _simular_edelap(monkeypatch)
    resultado_ocr = ResultadoOcr(TEXTO_FACTURA_EDELAP, 87.5)

    factura = modulo.ExtractorFacturaEnMemoria(extraer_documento_ocr=lambda contenido: resultado_ocr).extraer(
        b"PDF mixto"
    )

    _verificar_factura_edelap(factura)
    assert factura.metodo_extraccion == "ocr"
    assert factura.confianza_media_ocr == 87.5


def test_el_ocr_se_invoca_una_sola_vez_por_extraccion(monkeypatch):
    _simular_texto_nativo(monkeypatch, "")
    _simular_edelap(monkeypatch)
    ocr = OcrSimulado(texto=TEXTO_FACTURA_EDELAP)

    modulo.ExtractorFacturaEnMemoria(extraer_texto_ocr=ocr).extraer(b"PDF escaneado")

    assert len(ocr.llamadas) == 1


@pytest.mark.parametrize(
    "error",
    [
        OcrNoDisponibleError("Tesseract no disponible."),
        OcrTiempoExcedidoError("Tiempo agotado."),
        FacturaDistribuidoraIlegibleError("Texto ilegible."),
    ],
)
def test_los_errores_del_ocr_se_propagan_sin_envolverse(monkeypatch, error):
    _simular_texto_nativo(monkeypatch, "")
    ocr = OcrSimulado(error=error)

    with pytest.raises(type(error)) as info:
        modulo.ExtractorFacturaEnMemoria(extraer_texto_ocr=ocr).extraer(b"PDF escaneado")

    assert info.value is error


def test_un_pdf_que_no_se_puede_abrir_falla_sin_recurrir_al_ocr(monkeypatch):
    # Sin simular el texto nativo: bytes que no son un PDF hacen fallar la lectura nativa.
    ocr = OcrSimulado(texto="NO DEBE USARSE")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="No se pudo abrir"):
        modulo.ExtractorFacturaEnMemoria(extraer_texto_ocr=ocr).extraer(b"esto no es un PDF")

    assert ocr.llamadas == []


def test_el_texto_del_ocr_sin_campos_de_factura_se_rechaza_como_ilegible(monkeypatch):
    _simular_texto_nativo(monkeypatch, "")
    monkeypatch.setattr(modulo, "_normalizar_distribuidora", lambda texto: "EDELAP")
    ocr = OcrSimulado(texto=TEXTO_EDELAP_SIN_CAMPOS)

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="período"):
        modulo.ExtractorFacturaEnMemoria(extraer_texto_ocr=ocr).extraer(b"PDF escaneado")

    assert len(ocr.llamadas) == 1


def test_por_defecto_el_extractor_no_tiene_ocr():
    assert modulo.ExtractorFacturaEnMemoria()._extraer_texto_ocr is None


def test_obtener_texto_conserva_su_contrato_de_devolver_str(monkeypatch):
    _simular_texto_nativo(monkeypatch, TEXTO_FACTURA_EDELAP)

    texto = modulo.ExtractorFacturaEnMemoria()._obtener_texto(b"PDF simulado")

    assert isinstance(texto, str)
    assert texto == TEXTO_FACTURA_EDELAP


def test_extraer_respeta_sobrescritura_de_obtener_texto_y_su_origen(monkeypatch):
    _simular_edelap(monkeypatch)

    class ExtractorSobrescrito(modulo.ExtractorFacturaEnMemoria):
        def __init__(self) -> None:
            super().__init__()
            self.llamadas: list[bytes] = []

        def _obtener_texto(self, contenido_pdf: bytes) -> str:
            self.llamadas.append(contenido_pdf)
            return modulo._TextoConMetodo(TEXTO_FACTURA_EDELAP, "ocr")

    extractor = ExtractorSobrescrito()
    resultado = extractor.extraer(b"PDF provisto por la sobrescritura")

    _verificar_factura_edelap(resultado)
    assert extractor.llamadas == [b"PDF provisto por la sobrescritura"]
    assert resultado.metodo_extraccion == "ocr"


# --- Fallback apagado (sin OCR): se conserva el comportamiento anterior --------------------------------------------


@pytest.mark.parametrize("texto_nativo", ["", "  \n\t ", "\n\n"], ids=["vacio", "solo_blancos", "solo_saltos"])
def test_sin_ocr_un_pdf_sin_texto_se_rechaza_con_el_mensaje_de_siempre(monkeypatch, texto_nativo):
    _simular_texto_nativo(monkeypatch, texto_nativo)

    with pytest.raises(FacturaDistribuidoraIlegibleError) as info:
        modulo.ExtractorFacturaEnMemoria().extraer(b"PDF escaneado")

    assert str(info.value) == "El PDF no contiene texto extraíble."


def test_sin_ocr_un_pdf_con_poco_texto_se_sigue_parseando_como_antes(monkeypatch):
    # Con menos de 50 caracteres pero no vacío, antes se parseaba igual (y fallaba por la distribuidora o los campos).
    _simular_texto_nativo(monkeypatch, "FACTURA EDELAP")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Distribuidora no soportada"):
        modulo.ExtractorFacturaEnMemoria().extraer(b"PDF con poco texto")


def test_sin_ocr_un_texto_nativo_suficiente_se_parsea_normalmente(monkeypatch):
    _simular_texto_nativo(monkeypatch, TEXTO_FACTURA_EDELAP)
    _simular_edelap(monkeypatch)

    resultado = modulo.ExtractorFacturaEnMemoria().extraer(b"PDF simulado")

    _verificar_factura_edelap(resultado)


def test_sin_ocr_no_se_intenta_ningun_ocr_ni_se_tocan_los_componentes_de_tesseract(monkeypatch):
    # Si el fallback estuviera conectado, esto lanzaría: el test garantiza que apagado no se toca el OCR real.
    def no_debe_llamarse(*args, **kwargs):
        raise AssertionError("el OCR real no debe usarse con el fallback apagado")

    for nombre in ("verificar_tesseract", "rasterizar_pdf", "extraer_texto_ocr"):
        monkeypatch.setattr(f"src.infrastructure.ocr.texto_pdf_escaneado.{nombre}", no_debe_llamarse)
    _simular_texto_nativo(monkeypatch, "")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="no contiene texto extraíble"):
        modulo.ExtractorFacturaEnMemoria().extraer(b"PDF escaneado")


# --- Validación de formatos y conversión segura (Step 6.1) -----------------------------------------------------------
# Un valor mal formado (típico de un OCR ruidoso) no se adivina ni escapa como `ValueError`: se rechaza con el error
# de dominio que el router ya traduce a 422. Los datos son los del fixture sintético, cambiando un solo token.


def _extraer_variante(monkeypatch, viejo: str, nuevo: str):
    assert TEXTO_FACTURA_EDELAP.count(viejo) == 1, f"'{viejo}' tiene que estar una sola vez en el fixture"
    _simular_texto_nativo(monkeypatch, TEXTO_FACTURA_EDELAP.replace(viejo, nuevo))
    _simular_edelap(monkeypatch)
    return modulo.ExtractorFacturaEnMemoria().extraer(b"PDF simulado")


@pytest.mark.parametrize("mes", ["00", "13", "19", "99"])
def test_rechaza_un_periodo_con_el_mes_fuera_de_01_a_12(monkeypatch, mes):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="mes inválido"):
        _extraer_variante(monkeypatch, "202411 Nº", f"2024{mes} Nº")


@pytest.mark.parametrize(("mes", "periodo"), [("01", "2024-01"), ("12", "2024-12")])
def test_acepta_los_meses_limite_del_periodo(monkeypatch, mes, periodo):
    assert _extraer_variante(monkeypatch, "202411 Nº", f"2024{mes} Nº").periodo == periodo


@pytest.mark.parametrize("contratada", ["1.2.3", ".", "500.", ".5"])
def test_una_potencia_contratada_malformada_lanza_el_error_de_dominio_y_no_un_value_error(monkeypatch, contratada):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Potencia contratada punta"):
        _extraer_variante(monkeypatch, "Punta: 500.000", f"Punta: {contratada}")


def test_una_potencia_contratada_fuera_de_punta_malformada_lanza_el_error_de_dominio(monkeypatch):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Potencia contratada fuera de punta"):
        _extraer_variante(monkeypatch, "Fuera Punta: 450.000", "Fuera Punta: 4.5.0")


@pytest.mark.parametrize("total", ["1.23.456,78", "12.34,56", "1.2345,67"])
def test_un_total_a_pagar_con_miles_mal_agrupados_lanza_el_error_de_dominio(monkeypatch, total):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Total a pagar"):
        _extraer_variante(monkeypatch, "21.031.736,78", total)


@pytest.mark.parametrize(("total", "esperado"), [("0,50", 0.5), ("999,99", 999.99), ("1.000,00", 1000.0)])
def test_acepta_totales_validos_en_los_limites_del_formato(monkeypatch, total, esperado):
    assert _extraer_variante(monkeypatch, "21.031.736,78", total).total_a_pagar_ars == pytest.approx(esperado)


def test_una_potencia_registrada_que_no_cabe_en_un_float_lanza_el_error_de_dominio(monkeypatch):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Potencia registrada"):
        _extraer_variante(monkeypatch, "1.800 1049 R", f"1.800 {'9' * 400} R")


def test_una_potencia_registrada_en_cero_es_valida(monkeypatch):
    """Un cero es una lectura real (en las facturas de ejemplo hay filas con demanda 0 por cambio de medidor)."""
    resultado = _extraer_variante(monkeypatch, "605 800 1.000 800 R", "605 0 1.000 0 R")

    assert resultado.potencia_registrada_fuera_punta_kw == 750.0  # el máximo entre resto (0) y valle (750)


def test_rechaza_cero_dias_facturados(monkeypatch):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="al menos 1"):
        _extraer_variante(monkeypatch, "Días: 30", "Días: 0")


@pytest.mark.parametrize("dias", [1, 28, 31])
def test_acepta_los_dias_facturados_validos(monkeypatch, dias):
    assert _extraer_variante(monkeypatch, "Días: 30", f"Días: {dias}").dias_facturados == dias


@pytest.mark.parametrize("numero", ["-", "--", "123456-"])
def test_un_numero_de_factura_sin_el_formato_esperado_lanza_el_error_de_dominio(monkeypatch, numero):
    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Número de factura"):
        _extraer_variante(monkeypatch, "Nº de factura: 123456-1", f"Nº de factura: {numero}")


@pytest.mark.parametrize("numero", ["0020-01988580", "123456-1", "123456"])
def test_acepta_los_formatos_de_numero_de_factura_de_los_fixtures(monkeypatch, numero):
    resultado = _extraer_variante(monkeypatch, "Nº de factura: 123456-1", f"Nº de factura: {numero}")

    assert resultado.numero_factura == numero


def test_los_campos_opcionales_ausentes_siguen_quedando_en_none(monkeypatch):
    """La validación no vuelve obligatorios a los campos opcionales: sin "Días:" ni número de factura, `None`."""
    texto = TEXTO_FACTURA_EDELAP.replace("Días: 30", "").replace("Nº de factura: 123456-1", "")
    _simular_texto_nativo(monkeypatch, texto)
    _simular_edelap(monkeypatch)

    resultado = modulo.ExtractorFacturaEnMemoria().extraer(b"PDF simulado")

    assert resultado.dias_facturados is None
    assert resultado.numero_factura is None
    assert resultado.potencia_contratada_punta_kw == 500.0


def test_el_error_por_un_valor_malformado_no_incluye_el_valor_leido(monkeypatch):
    with pytest.raises(FacturaDistribuidoraIlegibleError) as excepcion:
        _extraer_variante(monkeypatch, "Punta: 500.000", "Punta: 7.7.7")

    assert "7.7.7" not in str(excepcion.value)


def test_un_valor_malformado_en_el_texto_del_ocr_tambien_se_rechaza_con_el_error_de_dominio(monkeypatch):
    """El texto del OCR pasa por los mismos formatos: un `1.2.3` leído por el OCR no llega como `ValueError`."""
    _simular_texto_nativo(monkeypatch, "")
    _simular_edelap(monkeypatch)
    ocr = OcrSimulado(TEXTO_FACTURA_EDELAP.replace("Punta: 500.000", "Punta: 1.2.3"))

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Potencia contratada punta"):
        modulo.ExtractorFacturaEnMemoria(extraer_texto_ocr=ocr).extraer(b"PDF simulado")

    assert len(ocr.llamadas) == 1
