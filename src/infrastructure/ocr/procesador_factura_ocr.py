# src/infrastructure/ocr/procesador_factura_ocr.py

"""Coordina clasificación, OCR selectivo y parsing en memoria de facturas PDF."""

from __future__ import annotations

from collections import defaultdict
from io import BytesIO
from pathlib import Path

import pdfplumber

from src.domain.sge.entities import FacturaDistribuidora
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.ocr.clasificador_paginas import (
    ResultadoPagina,
    TipoPagina,
    clasificar_paginas_pdf,
)
from src.infrastructure.ocr.extractor_texto_ocr import ResultadoOcr, _validar_resultado, extraer_palabras_ocr
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina
from src.infrastructure.ocr.rasterizador_pdf import DPI_POR_DEFECTO, rasterizar_paginas_pdf
from src.infrastructure.ocr.verificador_tesseract import verificar_tesseract
from src.infrastructure.pdfplumber.factura_parser_factory import FacturaParserFactory
from src.infrastructure.pdfplumber.parser_factura_distribuidora import (
    ParserFacturaEnergiaCammesa,
    ParserFacturaPotenciaEdelap,
)

DPI_OCR = DPI_POR_DEFECTO


def _entero_de_palabra(palabra: dict[str, object], campo: str) -> int:
    valor = palabra[campo]
    if not isinstance(valor, int) or isinstance(valor, bool):
        raise ValueError(f"El campo OCR {campo!r} debe ser un entero.")
    return valor


def _coordenada_de_palabra(palabra: dict[str, object], campo: str) -> float:
    valor = palabra[campo]
    if not isinstance(valor, (int, float)) or isinstance(valor, bool):
        raise ValueError(f"El campo OCR {campo!r} debe ser numérico.")
    return float(valor)


def reconocer_pdf_clasificado(contenido_pdf: bytes) -> ResultadoOcr | None:
    """Reconoce páginas escaneadas y combina su OCR con el texto nativo."""
    resultados = clasificar_paginas_pdf(contenido_pdf)
    ilegibles = [resultado.numero for resultado in resultados if resultado.tipo == TipoPagina.ILEGIBLE]
    if ilegibles:
        raise FacturaDistribuidoraIlegibleError(
            f"No se pueden procesar automáticamente las páginas ilegibles: {ilegibles}."
        )
    indices = [resultado.numero - 1 for resultado in resultados if resultado.tipo == TipoPagina.ESCANEADA]
    if not indices:
        return None

    verificar_tesseract()
    palabras_por_pagina = _extraer_palabras_ocr_por_pagina(contenido_pdf, resultados)
    palabras = [palabra for pagina in palabras_por_pagina.values() for palabra in pagina]
    confianzas: list[float] = []
    for palabra in palabras:
        confianza = palabra["conf"]
        if not isinstance(confianza, (int, float)) or isinstance(confianza, bool):
            raise ValueError("La confianza de una palabra OCR debe ser numérica.")
        confianzas.append(float(confianza))
    confianza_media = sum(confianzas) / len(confianzas) if confianzas else 0.0

    texto_ocr = _reconstruir_texto_ocr(palabras)
    texto_combinado = _extraer_texto_paginas(contenido_pdf, resultados, texto_ocr)
    _validar_resultado(texto_combinado, confianza_media)
    return ResultadoOcr(texto_combinado, confianza_media)


def _reconstruir_texto_ocr(palabras: list[dict[str, object]]) -> dict[int, str]:
    """Reconstruye texto por página a partir de las palabras OCR ordenadas por línea y posición."""
    lineas: dict[tuple[int, int, int, int], list[dict[str, object]]] = defaultdict(list)
    for palabra in palabras:
        clave = (
            _entero_de_palabra(palabra, "page_num"),
            _entero_de_palabra(palabra, "block_num"),
            _entero_de_palabra(palabra, "par_num"),
            _entero_de_palabra(palabra, "line_num"),
        )
        lineas[clave].append(palabra)

    por_pagina: dict[int, list[str]] = defaultdict(list)
    for clave in sorted(lineas):
        ordenadas = sorted(lineas[clave], key=lambda palabra: _coordenada_de_palabra(palabra, "x0"))
        texto_linea = " ".join(str(palabra["text"]) for palabra in ordenadas)
        if texto_linea:
            por_pagina[clave[0]].append(texto_linea)
    return {pagina: "\n".join(texto) for pagina, texto in por_pagina.items()}


def _extraer_texto_paginas(
    contenido_pdf: bytes,
    resultados: list[ResultadoPagina],
    texto_ocr: dict[int, str],
) -> str:
    """Combina texto nativo y OCR en orden de página sin materializar el PDF en disco."""
    textos: list[str] = []
    with pdfplumber.open(BytesIO(contenido_pdf)) as documento:
        for resultado in resultados:
            if resultado.tipo == TipoPagina.NATIVA:
                textos.append(documento.pages[resultado.numero - 1].extract_text() or "")
            elif resultado.tipo == TipoPagina.ESCANEADA:
                textos.append(texto_ocr.get(resultado.numero, ""))
            else:
                textos.append("")
    return "\n".join(textos)


def _extraer_palabras_nativas(contenido_pdf: bytes, indice_pagina: int) -> list[dict]:
    """Extrae palabras de una página PDF nativa desde memoria."""
    with pdfplumber.open(BytesIO(contenido_pdf)) as documento:
        return documento.pages[indice_pagina].extract_words()


def _extraer_palabras_ocr_por_pagina(
    contenido_pdf: bytes,
    resultados: list[ResultadoPagina],
) -> dict[int, list[dict]]:
    indices = [resultado.numero - 1 for resultado in resultados if resultado.tipo == TipoPagina.ESCANEADA]
    if not indices:
        return {}

    imagenes = rasterizar_paginas_pdf(contenido_pdf, indices, dpi=DPI_OCR)
    paginas = [preprocesar_pagina(imagenes[indice]) for indice in indices]
    palabras = extraer_palabras_ocr(
        paginas,
        dpi=DPI_OCR,
        numeros_paginas=[indice + 1 for indice in indices],
    )
    por_pagina: dict[int, list[dict]] = defaultdict(list)
    for palabra in palabras:
        por_pagina[palabra["page_num"]].append(palabra)
    return dict(por_pagina)


def _procesar_cammesa(
    parser: ParserFacturaEnergiaCammesa,
    contenido_pdf: bytes,
    ruta_pdf: str,
    planta_id: str,
    resultados: list[ResultadoPagina],
    palabras_ocr: dict[int, list[dict]],
) -> FacturaDistribuidora:
    primera = resultados[0]
    if primera.tipo == TipoPagina.ILEGIBLE:
        raise FacturaDistribuidoraIlegibleError("La primera página de la factura CAMMESA es ilegible.")
    palabras = (
        _extraer_palabras_nativas(contenido_pdf, 0)
        if primera.tipo == TipoPagina.NATIVA
        else palabras_ocr.get(primera.numero, [])
    )
    if not palabras:
        raise FacturaDistribuidoraIlegibleError("No se pudieron extraer palabras de la primera página de CAMMESA.")
    return parser.parsear_palabras(palabras, ruta_pdf, planta_id)


def _procesar_edelap(
    parser: ParserFacturaPotenciaEdelap,
    ruta_pdf: str,
    planta_id: str,
    resultados: list[ResultadoPagina],
    texto: str,
) -> FacturaDistribuidora:
    ilegibles = [resultado.numero for resultado in resultados if resultado.tipo == TipoPagina.ILEGIBLE]
    if ilegibles:
        raise FacturaDistribuidoraIlegibleError(
            f"No se puede procesar la factura EdeLAP porque las siguientes páginas son ilegibles: {ilegibles}."
        )
    return parser.parsear_texto(texto, ruta_pdf, planta_id)


def procesar_factura_pdf(
    contenido_pdf: bytes,
    ruta_pdf: str | Path,
    planta_id: str,
    tipo: str | None = None,
) -> FacturaDistribuidora:
    """Clasifica, reconoce y procesa una factura PDF completamente en memoria."""
    if not contenido_pdf:
        raise FacturaDistribuidoraIlegibleError("El contenido del PDF está vacío.")

    ruta = str(ruta_pdf)
    resultados = clasificar_paginas_pdf(contenido_pdf)
    palabras_ocr = _extraer_palabras_ocr_por_pagina(contenido_pdf, resultados)
    textos_ocr = _reconstruir_texto_ocr([palabra for pagina in palabras_ocr.values() for palabra in pagina])
    texto_completo = _extraer_texto_paginas(contenido_pdf, resultados, textos_ocr)
    parser = (
        FacturaParserFactory.crear_por_tipo(tipo)
        if tipo is not None
        else FacturaParserFactory.crear_por_texto(texto_completo)
    )

    if isinstance(parser, ParserFacturaEnergiaCammesa):
        return _procesar_cammesa(parser, contenido_pdf, ruta, planta_id, resultados, palabras_ocr)
    if isinstance(parser, ParserFacturaPotenciaEdelap):
        return _procesar_edelap(parser, ruta, planta_id, resultados, texto_completo)
    raise FacturaDistribuidoraIlegibleError("El parser seleccionado no soporta el procesamiento de facturas OCR.")
