# src/infrastructure/pdfplumber/extractor_factura_en_memoria.py
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.ocr.extractor_texto_ocr import ResultadoOcr, texto_nativo_es_insuficiente
from src.infrastructure.ocr.texto_pdf_escaneado import reconocer_pdf_escaneado
from src.infrastructure.pdfplumber.coherencia_factura import advertir_incoherencias
from src.infrastructure.pdfplumber.formatos_factura import (
    _dias_facturados,
    _numero_ar,
    _numero_entero,
    _numero_factura,
    _numero_kw,
    _periodo,
)
from src.infrastructure.pdfplumber.parser_factura_distribuidora import (
    _energia_registrada,
    _extraer_texto_desde_bytes,
    _normalizar_distribuidora,
)

logger = logging.getLogger(__name__)


METODO_TEXTO_NATIVO: Literal["texto_nativo"] = "texto_nativo"
METODO_OCR: Literal["ocr"] = "ocr"


@dataclass(frozen=True)
class _TextoObtenido:
    """El texto que se procesa, el camino por el que se obtuvo y, si fue OCR, la confianza media del motor."""

    texto: str
    metodo: Literal["texto_nativo", "ocr"]
    confianza_media_ocr: float | None = None


class ExtractorFacturaEnMemoria:
    """Extrae datos de facturas EDELAP desde bytes, sin persistencia.

    Usa el texto nativo del PDF (`pdfplumber`). Si es vacío o insuficiente (`texto_nativo_es_insuficiente`), por
    ejemplo en un escaneo, recurre al OCR: la función se inyecta para poder simularla en los tests. El texto,
    venga de donde venga, pasa por los mismos regexes.

    La función de OCR puede devolver el texto (`str`) o un `ResultadoOcr` con el texto y la confianza media. El
    resultado informa el camino que se usó (`metodo_extraccion`) y, solo si fue OCR y la función informó la
    confianza, la confianza media del motor (`confianza_media_ocr`).
    """

    def __init__(self, extraer_texto_ocr: Callable[[bytes], str | ResultadoOcr] = reconocer_pdf_escaneado) -> None:
        self._extraer_texto_ocr = extraer_texto_ocr

    def _obtener_texto(self, contenido_pdf: bytes) -> _TextoObtenido:
        texto_nativo = _extraer_texto_desde_bytes(contenido_pdf)
        if not texto_nativo_es_insuficiente(texto_nativo):
            return _TextoObtenido(texto_nativo, METODO_TEXTO_NATIVO)
        # Solo se registra la cantidad de caracteres: el texto puede tener datos privados.
        logger.info("Texto nativo insuficiente (%d caracteres): se recurre al OCR.", len(texto_nativo.strip()))
        reconocido = self._extraer_texto_ocr(contenido_pdf)
        if isinstance(reconocido, ResultadoOcr):
            return _TextoObtenido(reconocido.texto, METODO_OCR, reconocido.confianza_media)
        return _TextoObtenido(reconocido, METODO_OCR)

    def extraer(self, contenido_pdf: bytes) -> FacturaParseadaDTO:
        obtenido = self._obtener_texto(contenido_pdf)
        texto = obtenido.texto
        distribuidora = self._validar_distribuidora(texto)

        periodo, contratada_punta, contratada_fp = self._extraer_periodo_y_potencias(texto)
        adquirida_punta, adquirida_fp = self._extraer_potencias_registradas(texto)
        numero_factura, tarifa, dias = self._extraer_datos_factura(texto)
        importe_total = self._extraer_total_a_pagar(texto)
        energia = _energia_registrada(texto, "PDF recibido en memoria")

        factura = FacturaParseadaDTO(
            distribuidora=distribuidora,
            periodo=periodo,
            numero_factura=numero_factura,
            tarifa=tarifa,
            dias_facturados=dias,
            potencia_contratada_punta_kw=contratada_punta,
            potencia_contratada_fuera_punta_kw=contratada_fp,
            potencia_registrada_punta_kw=adquirida_punta,
            potencia_registrada_fuera_punta_kw=adquirida_fp,
            energia_registrada_activa_kwh=energia.total_kwh,
            energia_registrada_reactiva_punta_kvarh=energia.reactiva_punta_kvarh,
            energia_registrada_reactiva_resto_kvarh=energia.reactiva_resto_kvarh,
            energia_registrada_reactiva_valle_kvarh=energia.reactiva_valle_kvarh,
            total_a_pagar_ars=importe_total,
            metodo_extraccion=obtenido.metodo,
            confianza_media_ocr=obtenido.confianza_media_ocr,
        )

        # Step 6.2: solo registra advertencias internas, y solo de una extracción que ya se completó; no rechaza ni
        # cambia nada de lo extraído.
        advertir_incoherencias(texto, importe_total)
        return factura

    @staticmethod
    def _validar_distribuidora(texto: str) -> str:
        distribuidora = _normalizar_distribuidora(texto)

        if distribuidora != "EDELAP":
            raise FacturaDistribuidoraIlegibleError(
                f"Distribuidora no soportada por el extractor en memoria: {distribuidora}."
            )

        return distribuidora

    @staticmethod
    def _extraer_periodo_y_potencias(
        texto: str,
    ) -> tuple[str, float, float]:
        periodo_m = re.search(
            r"Per[ií]odo:\s*\n?\s*(\d{4})(\d{2})\s+N[ºo°]\s*de\s*factura",
            texto,
        )
        contratadas_m = re.search(
            r"Transporte Punta:\s*([\d.]+)\s*Transporte Fuera Punta:\s*([\d.]+)",
            texto,
        )

        if periodo_m is None or contratadas_m is None:
            raise FacturaDistribuidoraIlegibleError(
                "No se pudieron extraer el período o las potencias contratadas de la factura EDELAP."
            )

        periodo = _periodo(periodo_m.group(1), periodo_m.group(2))
        contratada_punta = _numero_kw(contratadas_m.group(1), "Potencia contratada punta")
        contratada_fp = _numero_kw(contratadas_m.group(2), "Potencia contratada fuera de punta")

        return periodo, contratada_punta, contratada_fp

    @staticmethod
    def _extraer_potencias_registradas(texto: str) -> tuple[float, float]:
        registrada: dict[str, float] = {}

        for franja, valor in re.findall(
            r"Potencia (punta|resto|valle) \d+ \d+ [\d.]+ (\d+) R",
            texto,
        ):
            registrada[franja] = max(
                registrada.get(franja, 0.0),
                _numero_entero(valor, "Potencia registrada"),
            )

        if "punta" not in registrada or not {"resto", "valle"} & registrada.keys():
            raise FacturaDistribuidoraIlegibleError(
                "No se pudo extraer la demanda de potencia registrada de la factura EDELAP."
            )

        adquirida_punta = registrada["punta"]
        adquirida_fp = max(
            registrada.get("resto", 0.0),
            registrada.get("valle", 0.0),
        )

        return adquirida_punta, adquirida_fp

    @staticmethod
    def _extraer_datos_factura(
        texto: str,
    ) -> tuple[str | None, str | None, int | None]:
        numero_factura = re.search(
            r"N[ºo°]\s*de\s*factura:\s*([\d-]+)",
            texto,
        )
        tarifa = re.search(r"Tipo de tarifa:\s*([A-Z0-9]+)", texto)
        dias = re.search(r"D[ií]as:\s*(\d+)", texto)

        return (
            _numero_factura(numero_factura.group(1)) if numero_factura else None,
            tarifa.group(1) if tarifa else None,
            _dias_facturados(dias.group(1)) if dias else None,
        )

    @staticmethod
    def _extraer_total_a_pagar(texto: str) -> float:
        vencimiento_m = re.search(
            r"Vencimientos Recargo\s*1[ºo°]\s*(?:2[ºo°]\s*)?\d{2}/\d{2}/\d{4}\s+([\d.]+,\d{2})",
            texto,
        )

        if vencimiento_m is None:
            raise FacturaDistribuidoraIlegibleError("No se pudo extraer el total a pagar de la factura EDELAP.")

        return _numero_ar(vencimiento_m.group(1), "Total a pagar")
