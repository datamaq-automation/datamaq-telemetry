# tests/infrastructure/ocr/test_procesador_factura_ocr.py

"""Pruebas del procesamiento integrado de facturas OCR."""

from unittest.mock import Mock

import pytest
from PIL import Image

import src.infrastructure.ocr.procesador_factura_ocr as modulo
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError, OcrTiempoExcedidoError
from src.infrastructure.ocr.clasificador_paginas import ResultadoPagina, TipoPagina
from src.infrastructure.pdfplumber.parser_factura_distribuidora import (
    ParserFacturaEnergiaCammesa,
    ParserFacturaPotenciaEdelap,
)


def _resultado(numero: int, tipo: TipoPagina) -> ResultadoPagina:
    return ResultadoPagina(numero, tipo, tipo == TipoPagina.ESCANEADA, 0, None, None, "fixture")


class _Pagina:
    def __init__(self, texto: str = "", palabras: list[dict] | None = None):
        self.texto = texto
        self.palabras = palabras or []

    def extract_text(self):
        return self.texto

    def extract_words(self):
        return self.palabras


class _Documento:
    def __init__(self, paginas: list[_Pagina]):
        self.pages = paginas

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


def _configurar_pdf(monkeypatch, paginas: list[_Pagina]) -> None:
    monkeypatch.setattr(modulo.pdfplumber, "open", lambda contenido: _Documento(paginas))


def _configurar_parser_edelap(monkeypatch, *, por_texto: bool = False, resultado=None):
    parser = object.__new__(ParserFacturaPotenciaEdelap)
    parser.parsear_texto = Mock(return_value=resultado or object())
    if por_texto:
        monkeypatch.setattr(
            modulo.FacturaParserFactory,
            "crear_por_texto",
            classmethod(lambda cls, texto: parser),
        )
    else:
        monkeypatch.setattr(
            modulo.FacturaParserFactory,
            "crear_por_tipo",
            classmethod(lambda cls, tipo: parser),
        )
    return parser


def _configurar_parser_cammesa(monkeypatch):
    parser = object.__new__(ParserFacturaEnergiaCammesa)
    parser.parsear_palabras = Mock(return_value=object())
    monkeypatch.setattr(
        modulo.FacturaParserFactory,
        "crear_por_tipo",
        classmethod(lambda cls, tipo: parser),
    )
    return parser


def test_edelap_nativo_detecta_parser_y_procesa_texto_en_memoria(monkeypatch):
    texto = "EDELAP factura texto nativo"
    _configurar_pdf(monkeypatch, [_Pagina(texto)])
    monkeypatch.setattr(modulo, "clasificar_paginas_pdf", Mock(return_value=[_resultado(1, TipoPagina.NATIVA)]))
    parser = _configurar_parser_edelap(monkeypatch, por_texto=True)
    extraer_ocr = Mock()
    monkeypatch.setattr(modulo, "extraer_palabras_ocr", extraer_ocr)

    resultado = modulo.procesar_factura_pdf(b"pdf", "factura.pdf", "planta-1")

    parser.parsear_texto.assert_called_once_with(texto, "factura.pdf", "planta-1")
    extraer_ocr.assert_not_called()
    assert resultado is parser.parsear_texto.return_value


def test_edelap_escaneado_rasteriza_y_entrega_texto_ocr_al_parser(monkeypatch):
    _configurar_pdf(monkeypatch, [_Pagina()])
    monkeypatch.setattr(modulo, "clasificar_paginas_pdf", Mock(return_value=[_resultado(1, TipoPagina.ESCANEADA)]))
    parser = _configurar_parser_edelap(monkeypatch)
    imagen = Image.new("RGB", (20, 20))
    rasterizar = Mock(return_value={0: imagen})
    OCR = Mock(
        return_value=[{"text": "EDELAP", "x0": 1, "top": 1, "page_num": 1, "block_num": 1, "par_num": 1, "line_num": 1}]
    )
    monkeypatch.setattr(modulo, "rasterizar_paginas_pdf", rasterizar)
    monkeypatch.setattr(modulo, "preprocesar_pagina", lambda pagina: pagina)
    monkeypatch.setattr(modulo, "extraer_palabras_ocr", OCR)

    modulo.procesar_factura_pdf(b"pdf", "factura.pdf", "planta-1", tipo="potencia")

    rasterizar.assert_called_once_with(b"pdf", [0], dpi=modulo.DPI_OCR)
    OCR.assert_called_once()
    assert parser.parsear_texto.call_args.args[0] == "EDELAP"


def test_cammesa_nativo_entrega_palabras_nativas_al_parser(monkeypatch):
    palabras = [{"text": "CAMMESA", "x0": 10, "top": 20}]
    _configurar_pdf(monkeypatch, [_Pagina("CAMMESA", palabras)])
    monkeypatch.setattr(modulo, "clasificar_paginas_pdf", Mock(return_value=[_resultado(1, TipoPagina.NATIVA)]))
    parser = _configurar_parser_cammesa(monkeypatch)

    modulo.procesar_factura_pdf(b"pdf", "cammesa.pdf", "planta-1", tipo="energia")

    parser.parsear_palabras.assert_called_once_with(palabras, "cammesa.pdf", "planta-1")


def test_rechaza_pagina_ilegible_de_edelap_antes_de_invocar_parser(monkeypatch):
    _configurar_pdf(monkeypatch, [_Pagina("EDELAP"), _Pagina()])
    monkeypatch.setattr(
        modulo,
        "clasificar_paginas_pdf",
        Mock(return_value=[_resultado(1, TipoPagina.NATIVA), _resultado(2, TipoPagina.ILEGIBLE)]),
    )
    parser = _configurar_parser_edelap(monkeypatch)

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="páginas son ilegibles"):
        modulo.procesar_factura_pdf(b"pdf", "factura.pdf", "planta-1", tipo="potencia")

    parser.parsear_texto.assert_not_called()


def test_propaga_error_de_ocr_sin_disfrazarlo(monkeypatch):
    _configurar_pdf(monkeypatch, [_Pagina()])
    monkeypatch.setattr(modulo, "clasificar_paginas_pdf", Mock(return_value=[_resultado(1, TipoPagina.ESCANEADA)]))
    error = OcrTiempoExcedidoError("timeout OCR")
    monkeypatch.setattr(modulo, "extraer_palabras_ocr", Mock(side_effect=error))
    monkeypatch.setattr(modulo, "rasterizar_paginas_pdf", Mock(return_value={0: Image.new("RGB", (10, 10))}))
    monkeypatch.setattr(modulo, "preprocesar_pagina", lambda pagina: pagina)

    with pytest.raises(OcrTiempoExcedidoError, match="timeout OCR"):
        modulo.procesar_factura_pdf(b"pdf", "factura.pdf", "planta-1", tipo="potencia")


def test_propaga_error_de_parser(monkeypatch):
    _configurar_pdf(monkeypatch, [_Pagina("EDELAP")])
    monkeypatch.setattr(modulo, "clasificar_paginas_pdf", Mock(return_value=[_resultado(1, TipoPagina.NATIVA)]))
    parser = _configurar_parser_edelap(monkeypatch)
    parser.parsear_texto.side_effect = FacturaDistribuidoraIlegibleError("faltan campos obligatorios")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="faltan campos"):
        modulo.procesar_factura_pdf(b"pdf", "factura.pdf", "planta-1", tipo="potencia")


def test_pdf_vacio_falla_antes_de_clasificar(monkeypatch):
    clasificar = Mock()
    monkeypatch.setattr(modulo, "clasificar_paginas_pdf", clasificar)

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="vacío"):
        modulo.procesar_factura_pdf(b"", "factura.pdf", "planta-1")

    assert not clasificar.called


def test_reconocer_pdf_clasificado_no_ejecuta_ocr_si_todas_las_paginas_son_nativas(monkeypatch):
    monkeypatch.setattr(modulo, "clasificar_paginas_pdf", Mock(return_value=[_resultado(1, TipoPagina.NATIVA)]))
    extraer_palabras = Mock()
    monkeypatch.setattr(modulo, "_extraer_palabras_ocr_por_pagina", extraer_palabras)

    assert modulo.reconocer_pdf_clasificado(b"pdf") is None
    extraer_palabras.assert_not_called()


def test_reconocer_pdf_clasificado_combina_texto_y_confianza_de_paginas_escaneadas(monkeypatch):
    monkeypatch.setattr(modulo, "clasificar_paginas_pdf", Mock(return_value=[_resultado(1, TipoPagina.ESCANEADA)]))
    monkeypatch.setattr(modulo, "verificar_tesseract", Mock())
    palabra = {
        "text": "EDELAP",
        "x0": 1.0,
        "page_num": 1,
        "block_num": 1,
        "par_num": 1,
        "line_num": 1,
        "conf": 87.5,
    }
    monkeypatch.setattr(modulo, "_extraer_palabras_ocr_por_pagina", lambda contenido, resultados: {1: [palabra]})
    monkeypatch.setattr(modulo, "_extraer_texto_paginas", lambda contenido, resultados, textos: "Factura EDELAP")
    validar = Mock()
    monkeypatch.setattr(modulo, "_validar_resultado", validar)

    resultado = modulo.reconocer_pdf_clasificado(b"pdf")

    assert resultado is not None
    assert resultado.texto == "Factura EDELAP"
    assert resultado.confianza_media == 87.5
    validar.assert_called_once_with("Factura EDELAP", 87.5)
