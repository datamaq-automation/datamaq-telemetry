# tests/infrastructure/ocr/test_procesador_factura_ocr.py

"""Pruebas del coordinador de clasificación, OCR y parsing de facturas."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.ocr import procesador_factura_ocr as modulo
from src.infrastructure.ocr.clasificador_paginas import TipoPagina
from src.infrastructure.pdfplumber.parser_factura_distribuidora import (
    ParserFacturaEnergiaCammesa,
    ParserFacturaPotenciaEdelap,
)


def _resultado(numero: int, tipo: TipoPagina) -> SimpleNamespace:
    """Construye un resultado de clasificación simplificado."""
    return SimpleNamespace(numero=numero, tipo=tipo)


class PaginaFalsa:
    """Simula una página PDF."""

    def __init__(self, texto="", palabras=None):
        self.texto = texto
        self.palabras = palabras or []

    def extract_text(self):
        return self.texto

    def extract_words(self):
        return self.palabras


class DocumentoFalso:
    """Simula un documento PDF abierto con pdfplumber."""

    def __init__(self, paginas):
        self.pages = paginas

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


def _configurar_pdf(monkeypatch, paginas):
    """Sustituye la apertura del PDF por un documento simulado."""
    monkeypatch.setattr(
        modulo.pdfplumber,
        "open",
        lambda contenido: DocumentoFalso(paginas),
    )


def _configurar_parser_edelap(monkeypatch):
    """Prepara un parser EdeLAP cuya ejecución pueda verificarse."""
    parser = object.__new__(ParserFacturaPotenciaEdelap)
    factura = object()

    parser.parsear_texto = Mock(return_value=factura)

    monkeypatch.setattr(
        modulo.FacturaParserFactory,
        "crear_por_tipo",
        classmethod(lambda cls, tipo: parser),
    )

    return parser, factura


def _configurar_parser_cammesa(monkeypatch):
    """Prepara un parser CAMMESA cuya ejecución pueda verificarse."""
    parser = object.__new__(ParserFacturaEnergiaCammesa)
    factura = object()

    parser.parsear_palabras = Mock(return_value=factura)

    monkeypatch.setattr(
        modulo.FacturaParserFactory,
        "crear_por_tipo",
        classmethod(lambda cls, tipo: parser),
    )

    return parser, factura


def _palabras_ocr(numero_pagina=1):
    """Genera palabras OCR con la estructura esperada por los parsers."""
    return [
        {
            "text": "CAMMESA",
            "x0": 10.0,
            "top": 20.0,
            "x1": 70.0,
            "bottom": 30.0,
            "width": 60.0,
            "height": 10.0,
            "conf": 95.0,
            "page_num": numero_pagina,
            "block_num": 1,
            "par_num": 1,
            "line_num": 1,
        }
    ]


def test_pdf_nativo_edelap_no_ejecuta_ocr(monkeypatch):
    """Un PDF nativo se procesa sin rasterización ni OCR."""
    resultados = [_resultado(1, TipoPagina.NATIVA)]
    _configurar_pdf(monkeypatch, [PaginaFalsa("Texto nativo EDELAP")])
    parser, factura = _configurar_parser_edelap(monkeypatch)

    clasificar = Mock(return_value=resultados)
    rasterizar = Mock()
    extraer_ocr = Mock()

    monkeypatch.setattr(modulo, "clasificar_paginas_pdf", clasificar)
    monkeypatch.setattr(modulo, "rasterizar_paginas_pdf", rasterizar)
    monkeypatch.setattr(modulo, "extraer_palabras_ocr", extraer_ocr)

    resultado = modulo.procesar_factura_pdf(
        b"pdf-falso",
        "factura.pdf",
        "planta-1",
        tipo="potencia",
    )

    assert resultado is factura
    rasterizar.assert_not_called()
    extraer_ocr.assert_not_called()
    parser.parsear_texto.assert_called_once_with(
        "Texto nativo EDELAP",
        "factura.pdf",
        "planta-1",
    )


def test_pdf_escaneado_edelap_ejecuta_ocr(monkeypatch):
    """Un PDF escaneado se rasteriza y su texto OCR llega al parser."""
    resultados = [_resultado(1, TipoPagina.ESCANEADA)]
    _configurar_pdf(monkeypatch, [PaginaFalsa()])
    parser, factura = _configurar_parser_edelap(monkeypatch)

    imagen = Image.new("RGB", (100, 100))
    palabras = _palabras_ocr()

    monkeypatch.setattr(
        modulo,
        "clasificar_paginas_pdf",
        Mock(return_value=resultados),
    )
    rasterizar = Mock(return_value={0: imagen})
    extraer_ocr = Mock(return_value=palabras)

    monkeypatch.setattr(modulo, "rasterizar_paginas_pdf", rasterizar)
    monkeypatch.setattr(modulo, "preprocesar_pagina", lambda imagen: imagen)
    monkeypatch.setattr(modulo, "extraer_palabras_ocr", extraer_ocr)

    resultado = modulo.procesar_factura_pdf(
        b"pdf-falso",
        "factura.pdf",
        "planta-1",
        tipo="potencia",
    )

    assert resultado is factura
    rasterizar.assert_called_once_with(b"pdf-falso", [0], dpi=300)
    extraer_ocr.assert_called_once()
    assert parser.parsear_texto.call_args.args[0] == "CAMMESA"


def test_pdf_mixto_combina_texto_nativo_y_ocr(monkeypatch):
    """Un PDF mixto conserva el orden del texto nativo y del texto OCR."""
    resultados = [
        _resultado(1, TipoPagina.NATIVA),
        _resultado(2, TipoPagina.ESCANEADA),
    ]
    _configurar_pdf(
        monkeypatch,
        [
            PaginaFalsa("Texto nativo"),
            PaginaFalsa(),
        ],
    )
    parser, factura = _configurar_parser_edelap(monkeypatch)

    imagen = Image.new("RGB", (100, 100))
    palabras = [
        {
            **palabra,
            "text": "Texto OCR",
        }
        for palabra in _palabras_ocr(numero_pagina=2)
    ]

    monkeypatch.setattr(
        modulo,
        "clasificar_paginas_pdf",
        Mock(return_value=resultados),
    )
    monkeypatch.setattr(
        modulo,
        "rasterizar_paginas_pdf",
        Mock(return_value={1: imagen}),
    )
    monkeypatch.setattr(modulo, "preprocesar_pagina", lambda imagen: imagen)
    monkeypatch.setattr(
        modulo,
        "extraer_palabras_ocr",
        Mock(return_value=palabras),
    )

    resultado = modulo.procesar_factura_pdf(
        b"pdf-falso",
        "factura.pdf",
        "planta-1",
        tipo="potencia",
    )

    assert resultado is factura
    texto = parser.parsear_texto.call_args.args[0]
    assert texto == "Texto nativo\nTexto OCR"


def test_cammesa_nativa_entrega_palabras_de_primera_pagina(monkeypatch):
    """CAMMESA recibe las palabras extraídas de su primera página nativa."""
    palabras = [
        {"text": "Periodo", "top": 10.0, "x0": 20.0},
        {"text": "Demandada", "top": 20.0, "x0": 30.0},
    ]

    resultados = [_resultado(1, TipoPagina.NATIVA)]
    _configurar_pdf(
        monkeypatch,
        [PaginaFalsa("Texto CAMMESA", palabras)],
    )
    parser, factura = _configurar_parser_cammesa(monkeypatch)

    monkeypatch.setattr(
        modulo,
        "clasificar_paginas_pdf",
        Mock(return_value=resultados),
    )
    extraer_ocr = Mock()
    monkeypatch.setattr(modulo, "extraer_palabras_ocr", extraer_ocr)

    resultado = modulo.procesar_factura_pdf(
        b"pdf-falso",
        "cammesa.pdf",
        "planta-1",
        tipo="energia",
    )

    assert resultado is factura
    parser.parsear_palabras.assert_called_once_with(
        palabras,
        "cammesa.pdf",
        "planta-1",
    )
    extraer_ocr.assert_not_called()


def test_cammesa_escaneada_entrega_palabras_ocr(monkeypatch):
    """CAMMESA recibe las palabras OCR de la primera página escaneada."""
    resultados = [_resultado(1, TipoPagina.ESCANEADA)]
    _configurar_pdf(monkeypatch, [PaginaFalsa()])
    parser, factura = _configurar_parser_cammesa(monkeypatch)

    imagen = Image.new("RGB", (100, 100))
    palabras = _palabras_ocr()

    monkeypatch.setattr(
        modulo,
        "clasificar_paginas_pdf",
        Mock(return_value=resultados),
    )
    monkeypatch.setattr(
        modulo,
        "rasterizar_paginas_pdf",
        Mock(return_value={0: imagen}),
    )
    monkeypatch.setattr(modulo, "preprocesar_pagina", lambda imagen: imagen)
    monkeypatch.setattr(
        modulo,
        "extraer_palabras_ocr",
        Mock(return_value=palabras),
    )

    resultado = modulo.procesar_factura_pdf(
        b"pdf-falso",
        "cammesa.pdf",
        "planta-1",
        tipo="energia",
    )

    assert resultado is factura
    parser.parsear_palabras.assert_called_once_with(
        palabras,
        "cammesa.pdf",
        "planta-1",
    )


def test_pdf_vacio_lanza_excepcion():
    """Un PDF vacío no debe iniciar el procesamiento."""
    with pytest.raises(FacturaDistribuidoraIlegibleError):
        modulo.procesar_factura_pdf(
            b"",
            "factura.pdf",
            "planta-1",
        )
