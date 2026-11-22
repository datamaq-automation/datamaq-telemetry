# tests/unit/test_extractor_factura_en_memoria.py
from types import SimpleNamespace

import pytest

from src.domain.telemetria.exceptions import (
    FacturaDistribuidoraIlegibleError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
)
from src.infrastructure.pdfplumber import extractor_factura_en_memoria as modulo

# Textos de al menos 50 caracteres: con menos, el extractor los trataría como texto nativo insuficiente y
# recurriría al OCR, que no es lo que estos tests quieren probar.
TEXTO_EDENOR = "FACTURA EDENOR " * 4
TEXTO_EDELAP_SIN_CAMPOS = "FACTURA EDELAP " * 4

TEXTO_FACTURA_EDELAP = """
    Período:
    202411 Nº de factura
    Transporte Punta: 500.000 Transporte Fuera Punta: 450.000
    Potencia punta 605 583 1.800 1049 R
    Potencia resto 605 583 1.800 800 R
    Potencia valle 605 583 1.800 750 R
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

    def __init__(self, texto: str = "", error: Exception | None = None) -> None:
        self.texto = texto
        self.error = error
        self.llamadas: list[bytes] = []

    def __call__(self, contenido_pdf: bytes) -> str:
        self.llamadas.append(contenido_pdf)
        if self.error is not None:
            raise self.error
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


# --- Fallback OCR -----------------------------------------------------------------------------------------------


def test_con_texto_nativo_suficiente_no_se_usa_el_ocr(monkeypatch):
    _simular_texto_nativo(monkeypatch, TEXTO_FACTURA_EDELAP)
    _simular_edelap(monkeypatch)
    ocr = OcrSimulado(texto="NO DEBE USARSE")

    resultado = modulo.ExtractorFacturaEnMemoria(extraer_texto_ocr=ocr).extraer(b"PDF simulado")

    _verificar_factura_edelap(resultado)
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
    assert ocr.llamadas == [b"PDF escaneado"]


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
