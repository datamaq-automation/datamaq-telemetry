# src/infrastructure/ocr/clasificador_paginas.py

"""Clasificación de páginas PDF según su contenido y calidad para OCR."""

from dataclasses import dataclass
from enum import Enum
from io import BytesIO

import pdfplumber
from pdfplumber.page import Page
from PIL import ImageStat

from src.infrastructure.ocr.rasterizador_pdf import rasterizar_paginas_pdf


class TipoPagina(str, Enum):
    NATIVA = "nativa"
    ESCANEADA = "escaneada"
    ILEGIBLE = "ilegible"


@dataclass(frozen=True)
class ResultadoPagina:
    numero: int
    tipo: TipoPagina
    requiere_ocr: bool
    caracteres_extraidos: int
    resolucion_dpi: float | None
    contraste: float | None
    motivo: str


def _calcular_resolucion_dpi(
    pagina: Page,
    cobertura_minima: float = 0.5,
) -> float | None:
    """Estima los DPI de la imagen que cubre una parte significativa de la página."""
    area_pagina = pagina.width * pagina.height
    if area_pagina <= 0:
        return None

    candidatos = []
    for imagen in pagina.images:
        ancho_puntos = imagen.get("x1", 0) - imagen.get("x0", 0)
        alto_puntos = imagen.get("y1", 0) - imagen.get("y0", 0)
        tamano_original = imagen.get("srcsize")
        if not tamano_original or len(tamano_original) != 2:
            continue

        ancho_pixeles, alto_pixeles = tamano_original
        if min(ancho_puntos, alto_puntos, ancho_pixeles, alto_pixeles) <= 0:
            continue

        cobertura = ancho_puntos * alto_puntos / area_pagina
        if cobertura < cobertura_minima:
            continue

        dpi = min(ancho_pixeles * 72 / ancho_puntos, alto_pixeles * 72 / alto_puntos)
        candidatos.append((cobertura, dpi))

    if not candidatos:
        return None
    return max(candidatos, key=lambda candidato: candidato[0])[1]


def _crear_resultado(
    indice: int,
    tipo: TipoPagina,
    caracteres: int,
    resolucion: float | None = None,
    contraste: float | None = None,
) -> ResultadoPagina:
    requiere_ocr = tipo == TipoPagina.ESCANEADA
    motivos = {
        TipoPagina.NATIVA: "La página contiene texto extraíble suficiente.",
        TipoPagina.ESCANEADA: "Página sin texto extraíble, con calidad suficiente para intentar OCR.",
        TipoPagina.ILEGIBLE: "La página no reúne los criterios mínimos para procesarse con OCR automáticamente.",
    }
    return ResultadoPagina(
        numero=indice + 1,
        tipo=tipo,
        requiere_ocr=requiere_ocr,
        caracteres_extraidos=caracteres,
        resolucion_dpi=resolucion,
        contraste=contraste,
        motivo=motivos[tipo],
    )


def clasificar_paginas_pdf(
    contenido_pdf: bytes,
    caracteres_minimos: int = 20,
    dpi_minimos: float = 150.0,
    contraste_minimo: float = 15.0,
) -> list[ResultadoPagina]:
    """Clasifica las páginas como nativas, escaneadas o ilegibles."""
    if not contenido_pdf:
        raise ValueError("El contenido del PDF está vacío.")
    if caracteres_minimos < 0:
        raise ValueError("El mínimo de caracteres no puede ser negativo.")
    if dpi_minimos <= 0:
        raise ValueError("El DPI mínimo debe ser mayor que cero.")
    if contraste_minimo < 0:
        raise ValueError("El contraste mínimo no puede ser negativo.")

    with pdfplumber.open(BytesIO(contenido_pdf)) as documento:
        if not documento.pages:
            raise ValueError("El PDF no contiene páginas.")

        textos = [(pagina.extract_text() or "").strip() for pagina in documento.pages]
        indices_sin_texto = [i for i, texto in enumerate(textos) if len(texto) < caracteres_minimos]
        imagenes = rasterizar_paginas_pdf(contenido_pdf, indices_sin_texto)

        resultados = []
        for indice, (pagina, texto) in enumerate(zip(documento.pages, textos, strict=True)):
            if len(texto) >= caracteres_minimos:
                resultados.append(_crear_resultado(indice, TipoPagina.NATIVA, len(texto)))
                continue

            imagen = imagenes[indice]
            contraste = ImageStat.Stat(imagen.convert("L")).stddev[0]
            resolucion = _calcular_resolucion_dpi(pagina)
            tipo = (
                TipoPagina.ESCANEADA
                if resolucion is not None and resolucion >= dpi_minimos and contraste >= contraste_minimo
                else TipoPagina.ILEGIBLE
            )
            resultados.append(_crear_resultado(indice, tipo, len(texto), resolucion, contraste))

    return resultados
