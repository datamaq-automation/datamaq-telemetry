"""Clasificación de páginas PDF según su contenido y calidad para OCR."""

from dataclasses import dataclass
from enum import Enum
from io import BytesIO

import pdfplumber
from PIL import Image, ImageStat

from src.infrastructure.ocr.rasterizador_pdf import rasterizar_pdf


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
    pagina: pdfplumber.page.Page,
    cobertura_minima: float = 0.5,
) -> float | None:
    """Estima los DPI originales de la imagen que cubre una parte significativa de la página."""
    candidatos = []

    area_pagina = pagina.width * pagina.height

    if area_pagina <= 0:
        return None

    for imagen in pagina.images:
        ancho_puntos = imagen.get("x1", 0) - imagen.get("x0", 0)
        alto_puntos = imagen.get("y1", 0) - imagen.get("y0", 0)
        tamano_original = imagen.get("srcsize")

        if not tamano_original or len(tamano_original) != 2:
            continue

        ancho_pixeles, alto_pixeles = tamano_original

        if min(ancho_puntos, alto_puntos, ancho_pixeles, alto_pixeles) <= 0:
            continue

        cobertura = (ancho_puntos * alto_puntos) / area_pagina

        if cobertura < cobertura_minima:
            continue

        dpi_horizontal = ancho_pixeles * 72 / ancho_puntos
        dpi_vertical = alto_pixeles * 72 / alto_puntos

        dpi = min(dpi_horizontal, dpi_vertical)
        candidatos.append((cobertura, dpi))

    if not candidatos:
        return None

    # Se utiliza la imagen con mayor cobertura de la página.
    return max(candidatos, key=lambda candidato: candidato[0])[1]


def _calcular_contraste(imagen: Image.Image) -> float:
    """Calcula la desviación estándar de los niveles de gris."""
    escala_grises = imagen.convert("L")
    return ImageStat.Stat(escala_grises).stddev[0]


def clasificar_paginas_pdf(
    contenido_pdf: bytes,
    caracteres_minimos: int = 20,
    dpi_minimos: float = 150.0,
    contraste_minimo: float = 15.0,
) -> list[ResultadoPagina]:
    """Clasifica cada página como nativa, escaneada o ilegible.

    Las páginas con texto extraíble suficiente se consideran nativas.
    Las páginas sin texto se evalúan mediante cobertura de imagen,
    resolución estimada y contraste.

    Los umbrales son configurables y deben validarse con documentos reales.
    El rasterizador conserva su límite de cinco páginas por documento.
    """
    if not contenido_pdf:
        raise ValueError("El contenido del PDF está vacío.")

    if caracteres_minimos < 0:
        raise ValueError("El mínimo de caracteres no puede ser negativo.")

    if dpi_minimos <= 0:
        raise ValueError("El DPI mínimo debe ser mayor que cero.")

    if contraste_minimo < 0:
        raise ValueError("El contraste mínimo no puede ser negativo.")

    resultados = []

    with pdfplumber.open(BytesIO(contenido_pdf)) as documento:
        cantidad_paginas = len(documento.pages)

        if cantidad_paginas == 0:
            raise ValueError("El PDF no contiene páginas.")

        textos = [pagina.extract_text() or "" for pagina in documento.pages]

        indices_sin_texto = [
            indice
            for indice, texto in enumerate(textos)
            if len(texto.strip()) < caracteres_minimos
        ]

        imagenes = []

        if indices_sin_texto:
            # Se respeta el límite de páginas del rasterizador.
            imagenes = rasterizar_pdf(contenido_pdf)

        for indice, pagina in enumerate(documento.pages):
            texto = textos[indice].strip()
            cantidad_caracteres = len(texto)

            if cantidad_caracteres >= caracteres_minimos:
                resultados.append(
                    ResultadoPagina(
                        numero=indice + 1,
                        tipo=TipoPagina.NATIVA,
                        requiere_ocr=False,
                        caracteres_extraidos=cantidad_caracteres,
                        resolucion_dpi=None,
                        contraste=None,
                        motivo="La página contiene texto extraíble suficiente.",
                    )
                )
                continue

            resolucion = _calcular_resolucion_dpi(pagina)
            contraste = _calcular_contraste(imagenes[indice])

            es_escaneada = (
                resolucion is not None
                and resolucion >= dpi_minimos
                and contraste >= contraste_minimo
            )

            resultados.append(
                ResultadoPagina(
                    numero=indice + 1,
                    tipo=TipoPagina.ESCANEADA if es_escaneada else TipoPagina.ILEGIBLE,
                    requiere_ocr=es_escaneada,
                    caracteres_extraidos=cantidad_caracteres,
                    resolucion_dpi=resolucion,
                    contraste=contraste,
                    motivo=(
                        "Página sin texto extraíble, con imagen de cobertura y calidad "
                        "suficientes para intentar OCR."
                        if es_escaneada
                        else "La página no reúne los criterios mínimos para procesarse "
                        "con OCR automáticamente."
                    ),
                )
            )

    return resultados
