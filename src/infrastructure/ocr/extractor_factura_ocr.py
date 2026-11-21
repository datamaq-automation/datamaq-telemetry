"""src/infrastructure/ocr/extractor_factura_ocr.py — Extractor OCR para facturas escaneadas o fotografiadas.

Canal 2 (Foto o Escaneo Asistido por OCR con Confirmación Humana) conforme a:
- specs/facturas-foto-ocr-validado.md
- decisions/2026-11-21_aprobacion-tesseract-ocr-backend-vps.md
- decisions/2026-11-08_politica-ingesta-facturas-tres-canales.md
"""

import re

from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.ocr.extractor_texto_ocr import extraer_texto_ocr
from src.infrastructure.ocr.preprocesador_imagen import preprocesar_pagina
from src.infrastructure.ocr.rasterizador_pdf import rasterizar_con_poppler, rasterizar_pdf

_MESES = {
    "enero": "01",
    "febrero": "02",
    "marzo": "03",
    "abril": "04",
    "mayo": "05",
    "junio": "06",
    "julio": "07",
    "agosto": "08",
    "septiembre": "09",
    "setiembre": "09",
    "octubre": "10",
    "noviembre": "11",
    "diciembre": "12",
}


def _parsear_numero_ar(texto: str) -> float | None:
    """Convierte importes en formato AR ('1.500,00' o '1500') a float."""
    try:
        limpio = texto.strip().replace("$", "").strip()
        if "," in limpio and "." in limpio:
            # Formato 1.500,00
            limpio = limpio.replace(".", "").replace(",", ".")
        elif "," in limpio:
            limpio = limpio.replace(",", ".")
        return float(limpio)
    except (ValueError, TypeError):
        return None


class ExtractorFacturaOcr:
    """Servicio de extracción de facturas asistido por OCR local (Tesseract).

    Extrae texto de imágenes o PDFs escaneados y propone campos para confirmación humana.
    """

    def __init__(
        self,
        idioma: str = "spa",
        timeout_total_s: float = 60.0,
        usar_poppler: bool = True,
    ) -> None:
        self._idioma = idioma
        self._timeout_total_s = timeout_total_s
        self._usar_poppler = usar_poppler

    def extraer(self, contenido_pdf: bytes) -> FacturaParseadaDTO:
        if not contenido_pdf:
            raise FacturaDistribuidoraIlegibleError("El archivo PDF está vacío.")

        # 1. Rasterizado (Poppler con fallback a pypdfium2)
        if self._usar_poppler:
            paginas = rasterizar_con_poppler(contenido_pdf)
        else:
            paginas = rasterizar_pdf(contenido_pdf)

        if not paginas:
            raise FacturaDistribuidoraIlegibleError("El PDF no contiene páginas para procesar por OCR.")

        # 2. Preprocesamiento de imágenes
        paginas_limpias = [preprocesar_pagina(p) for p in paginas]

        # 3. Extracción de texto con Tesseract
        texto_ocr = extraer_texto_ocr(
            paginas_limpias,
            idioma=self._idioma,
            timeout_total_s=self._timeout_total_s,
        )

        # 4. Extracción de campos sobre texto reconocido
        return self._parsear_texto_ocr(texto_ocr)

    def _parsear_texto_ocr(self, texto: str) -> FacturaParseadaDTO:
        distribuidora = self._extraer_distribuidora(texto)
        periodo = self._extraer_periodo(texto)
        numero_factura = self._extraer_numero_factura(texto)
        tarifa = self._extraer_tarifa(texto)
        dias_facturados = self._extraer_dias(texto)
        total_a_pagar = self._extraer_total(texto)

        potencia_contratada = self._extraer_potencia_contratada(texto)
        potencia_registrada = self._extraer_potencia_registrada(texto)
        energia_activa = self._extraer_energia_activa(texto)

        return FacturaParseadaDTO(
            distribuidora=distribuidora,
            periodo=periodo,
            numero_factura=numero_factura,
            tarifa=tarifa,
            dias_facturados=dias_facturados,
            potencia_contratada_punta_kw=potencia_contratada,
            potencia_registrada_punta_kw=potencia_registrada,
            energia_registrada_activa_kwh=energia_activa,
            total_a_pagar_ars=total_a_pagar if total_a_pagar is not None else 0.0,
            origen_extraccion="ocr",
            advertencia=(
                "Extracción asistida por OCR (escaneo/foto): validación y confirmación humana "
                "obligatoria campo por campo antes de persistir."
            ),
        )

    @staticmethod
    def _extraer_distribuidora(texto: str) -> str:
        texto_upper = texto.upper()
        if "EDELAP" in texto_upper or "DISTRIBUIDORA LA PLATA" in texto_upper:
            return "EDELAP"
        if "EDENOR" in texto_upper or "DISTRIBUIDORA Y COMERCIALIZADORA NORTE" in texto_upper:
            return "EDENOR"
        if "EDESUR" in texto_upper or "DISTRIBUIDORA SUR" in texto_upper:
            return "EDESUR"
        if "COOPERATIVA" in texto_upper:
            return "COOPERATIVA"
        return "DESCONOCIDA"

    @staticmethod
    def _extraer_periodo(texto: str) -> str | None:
        # Formato YYYY-MM o YYYY/MM
        m = re.search(r"per[ií]odo[:\s]*(\d{4})[-/](\d{2})", texto, re.IGNORECASE)
        if m:
            return f"{m.group(1)}-{m.group(2)}"

        # Formato YYYYMM (ej. 202411)
        m = re.search(r"per[ií]odo[:\s\n]*(\d{4})(\d{2})", texto, re.IGNORECASE)
        if m:
            return f"{m.group(1)}-{m.group(2)}"

        # Formato nombre_mes YYYY (ej. octubre 2026)
        m = re.search(
            r"(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)\s+(?:de\s+)?(\d{4})",
            texto,
            re.IGNORECASE,
        )
        if m:
            mes = _MESES.get(m.group(1).lower())
            if mes:
                return f"{m.group(2)}-{mes}"

        return None

    @staticmethod
    def _extraer_numero_factura(texto: str) -> str | None:
        m = re.search(r"n[ºo°]\s*de\s*factura[:\s]*([\d-]+)", texto, re.IGNORECASE)
        if m:
            return m.group(1)
        m = re.search(
            r"(?:factura|comprobante)(?:\s*(?:n[ºo°.]?|num|numero))?[:\s#]*([\d-]+)",
            texto,
            re.IGNORECASE,
        )
        if m:
            return m.group(1)
        return None

    @staticmethod
    def _extraer_tarifa(texto: str) -> str | None:
        m = re.search(r"(?:tipo\s*de\s*tarifa|tarifa)[:\s]*([A-Z0-9\s]+?)(?:\n|$|\s{2,})", texto, re.IGNORECASE)
        if m:
            return m.group(1).strip()
        return None

    @staticmethod
    def _extraer_dias(texto: str) -> int | None:
        m = re.search(r"d[ií]as(?:\s*facturados)?[:\s]*(\d+)", texto, re.IGNORECASE)
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                return None
        return None

    @staticmethod
    def _extraer_total(texto: str) -> float | None:
        # Formato EDELAP Vencimientos Recargo
        m = re.search(
            r"Vencimientos Recargo\s*1[ºo°]\s*(?:2[ºo°]\s*)?\d{2}/\d{2}/\d{4}\s+([\d.]+,\d{2})",
            texto,
        )
        if m:
            val = _parsear_numero_ar(m.group(1))
            if val is not None:
                return val

        # Formato "Total a pagar: $ X"
        m = re.search(r"total\s*(?:a\s*pagar)?[:\s$]*([\d.]+,\d{2}|[\d.]+)", texto, re.IGNORECASE)
        if m:
            val = _parsear_numero_ar(m.group(1))
            if val is not None:
                return val

        # Formato "X pesos"
        m = re.search(r"([\d.]+,\d{2}|[\d.]+)\s*pesos", texto, re.IGNORECASE)
        if m:
            val = _parsear_numero_ar(m.group(1))
            if val is not None:
                return val

        return None

    @staticmethod
    def _extraer_potencia_contratada(texto: str) -> float | None:
        # Formato Transporte Punta EDELAP
        m = re.search(r"Transporte Punta:\s*([\d.]+)", texto)
        if m:
            return _parsear_numero_ar(m.group(1))

        # Formato genérico "Potencia contratada: X kW"
        m = re.search(r"potencia\s*contratada(?:\s*punta)?[:\s]*([\d.,]+)", texto, re.IGNORECASE)
        if m:
            return _parsear_numero_ar(m.group(1))

        return None

    @staticmethod
    def _extraer_potencia_registrada(texto: str) -> float | None:
        # Formato EDELAP "Potencia punta ... X R"
        m = re.search(r"Potencia punta \d+ \d+ [\d.]+ (\d+) R", texto)
        if m:
            return _parsear_numero_ar(m.group(1))

        # Formato genérico "Potencia registrada: X kW"
        m = re.search(r"potencia\s*(?:registrada|maxima|adquirida)[:\s]*([\d.,]+)", texto, re.IGNORECASE)
        if m:
            return _parsear_numero_ar(m.group(1))

        return None

    @staticmethod
    def _extraer_energia_activa(texto: str) -> float | None:
        m = re.search(r"energ[ií]a\s*(?:activa|registrada)?[:\s]*([\d.,]+)", texto, re.IGNORECASE)
        if m:
            return _parsear_numero_ar(m.group(1))
        return None
