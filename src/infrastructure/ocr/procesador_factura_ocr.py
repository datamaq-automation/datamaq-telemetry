# src/infrastructure/ocr/procesador_factura_ocr.py

"""Coordina clasificación, OCR y parsing de facturas de distribuidoras."""

from __future__ import annotations

from collections import defaultdict
from io import BytesIO
from pathlib import Path

import pdfplumber

from src.domain.sge.entities import FacturaDistribuidora
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.ocr.clasificador_paginas import (
    TipoPagina,
    clasificar_paginas_pdf,
)
from src.infrastructure.ocr.extractor_texto_ocr import extraer_palabras_ocr
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina
from src.infrastructure.ocr.rasterizador_pdf import rasterizar_paginas_pdf
from src.infrastructure.pdfplumber.factura_parser_factory import FacturaParserFactory
from src.infrastructure.pdfplumber.parser_factura_distribuidora import (
    ParserFacturaEnergiaCammesa,
    ParserFacturaPotenciaEdelap,
)

DPI_OCR = 300


def _reconstruir_texto_ocr(palabras: list[dict]) -> str:
    """Reconstruye líneas de texto conservando el orden de las páginas."""
    grupos: dict[tuple[int, int, int, int], list[dict]] = defaultdict(list)

    for palabra in palabras:
        clave = (
            palabra["page_num"],
            palabra["block_num"],
            palabra["par_num"],
            palabra["line_num"],
        )
        grupos[clave].append(palabra)

    lineas = []

    for clave in sorted(grupos):
        palabras_linea = sorted(grupos[clave], key=lambda p: p["x0"])
        texto_linea = " ".join(p["text"] for p in palabras_linea)
        if texto_linea:
            lineas.append((clave[0], clave[1], clave[2], clave[3], texto_linea))

    return "\n".join(linea[4] for linea in lineas)


def _obtener_palabras_ocr_por_pagina(contenido_pdf, resultados):
    """Rasteriza y extrae palabras OCR únicamente de páginas escaneadas."""
    indices_ocr = [
        resultado.numero - 1
        for resultado in resultados
        if resultado.tipo == TipoPagina.ESCANEADA
    ]
    if not indices_ocr:
        return {}

    imagenes_por_indice = rasterizar_paginas_pdf(
        contenido_pdf, indices_ocr, dpi=DPI_OCR
    )
    imagenes = [
        preprocesar_pagina(imagenes_por_indice[indice])
        for indice in indices_ocr
    ]
    palabras_ocr = extraer_palabras_ocr(
        imagenes,
        dpi=DPI_OCR,
        numeros_paginas=[indice + 1 for indice in indices_ocr],
    )

    palabras_por_pagina = defaultdict(list)
    for palabra in palabras_ocr:
        palabras_por_pagina[palabra["page_num"]].append(palabra)
    return dict(palabras_por_pagina)


def _combinar_textos_paginas(contenido_pdf, resultados, palabras_por_pagina):
    """Combina texto nativo y OCR respetando el orden de las páginas."""
    texto_ocr = {
        numero: _reconstruir_texto_ocr(palabras)
        for numero, palabras in palabras_por_pagina.items()
    }
    textos = []
    with pdfplumber.open(BytesIO(contenido_pdf)) as documento:
        for resultado in resultados:
            pagina = documento.pages[resultado.numero - 1]
            if resultado.tipo == TipoPagina.NATIVA:
                textos.append(pagina.extract_text() or "")
            elif resultado.tipo == TipoPagina.ESCANEADA:
                textos.append(texto_ocr.get(resultado.numero, ""))
            else:
                textos.append("")
    return "\n".join(textos)


def _procesar_factura_cammesa(
    parser_factura, resultados, palabras_por_pagina,
    contenido_pdf, ruta_pdf, planta_id,
):
    """Entrega al parser CAMMESA las palabras de su primera página."""
    primera_pagina = resultados[0]
    if primera_pagina.tipo == TipoPagina.ILEGIBLE:
        raise FacturaDistribuidoraIlegibleError(
            "La primera página de la factura CAMMESA es ilegible."
        )

    if primera_pagina.tipo == TipoPagina.NATIVA:
        with pdfplumber.open(BytesIO(contenido_pdf)) as documento:
            palabras = documento.pages[0].extract_words()
    else:
        palabras = palabras_por_pagina.get(1, [])

    if not palabras:
        raise FacturaDistribuidoraIlegibleError(
            "No se pudieron extraer palabras de la primera página de CAMMESA."
        )
    return parser_factura.parsear_palabras(
        palabras, str(ruta_pdf), planta_id
    )


def _procesar_factura_edelap(
    parser_factura, resultados, texto_completo, ruta_pdf, planta_id,
):
    """Valida las páginas y entrega el texto completo al parser EdeLAP."""
    paginas_ilegibles = [
        resultado.numero
        for resultado in resultados
        if resultado.tipo == TipoPagina.ILEGIBLE
    ]
    if paginas_ilegibles:
        raise FacturaDistribuidoraIlegibleError(
            "No se puede procesar la factura EdeLAP porque las siguientes "
            f"páginas son ilegibles: {paginas_ilegibles}."
        )
    return parser_factura.parsear_texto(
        texto_completo, str(ruta_pdf), planta_id
    )


def procesar_factura_pdf(
    contenido_pdf: bytes,
    ruta_pdf: str | Path,
    planta_id: str,
    tipo: str | None = None,
) -> FacturaDistribuidora:
    """Clasifica las páginas, aplica OCR cuando corresponde y procesa la factura."""
    if not contenido_pdf:
        raise FacturaDistribuidoraIlegibleError("El contenido del PDF está vacío.")

    resultados = clasificar_paginas_pdf(contenido_pdf)
    palabras_por_pagina = _obtener_palabras_ocr_por_pagina(
        contenido_pdf, resultados
    )
    texto_completo = _combinar_textos_paginas(
        contenido_pdf, resultados, palabras_por_pagina
    )

    if tipo:
        parser_factura = FacturaParserFactory.crear_por_tipo(tipo)
    else:
        parser_factura = FacturaParserFactory.crear_por_texto(texto_completo)

    if isinstance(parser_factura, ParserFacturaEnergiaCammesa):
        return _procesar_factura_cammesa(
            parser_factura, resultados, palabras_por_pagina,
            contenido_pdf, ruta_pdf, planta_id,
        )

    if isinstance(parser_factura, ParserFacturaPotenciaEdelap):
        return _procesar_factura_edelap(
            parser_factura, resultados, texto_completo, ruta_pdf, planta_id
        )

    raise FacturaDistribuidoraIlegibleError(
        "El parser seleccionado no tiene soporte para el procesamiento OCR."
    )
