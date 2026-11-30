# src/infrastructure/pdfplumber/extractor_factura_en_memoria.py
import logging
import re
from collections.abc import Callable
from typing import Literal

from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.ocr.extractor_texto_ocr import ResultadoOcr, texto_nativo_es_insuficiente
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
    _extraer_importes_edelap,
    _extraer_texto_desde_bytes,
    _normalizar_distribuidora,
)

logger = logging.getLogger(__name__)
MetodoExtraccion = Literal["texto_nativo", "ocr"]


def _extraer_exceso_potencia_edelap(texto: str) -> float | None:
    """Extrae cargos impresos por exceso de potencia, separados del cargo base de transporte."""
    importes = re.findall(
        r"Exceso de Potencia (?:en|Fuera de) Pico Transporte\s*\d+kW\s*\*[\d.,]+\s*\$/kW\s*([\d.]+,\d{2})",
        texto,
    )
    return sum(_numero_ar(importe) for importe in importes) if importes else None


class _TextoConMetodo(str):
    metodo_extraccion: MetodoExtraccion
    confianza_media_ocr: float | None

    def __new__(
        cls,
        texto: str,
        metodo_extraccion: MetodoExtraccion,
        confianza_media_ocr: float | None = None,
    ) -> "_TextoConMetodo":
        instancia = super().__new__(cls, texto)
        instancia.metodo_extraccion = metodo_extraccion
        instancia.confianza_media_ocr = confianza_media_ocr
        return instancia


class ExtractorFacturaEnMemoria:
    """Extrae datos de facturas EDELAP desde bytes, sin persistencia.

    Usa el texto nativo del PDF (`pdfplumber`). Si es vacío o insuficiente (`texto_nativo_es_insuficiente`), por
    ejemplo en un escaneo, recurre al OCR: la función se inyecta para poder simularla en los tests. El texto,
    venga de donde venga, pasa por los mismos regexes.

    El OCR es opcional y por defecto no hay ninguno (`extraer_texto_ocr=None`): el fallback queda apagado y el
    extractor se comporta como antes de incorporarlo. Quien lo construye decide si lo activa (ver
    `OCR_FALLBACK_HABILITADO` en `Settings`).
    """

    def __init__(
        self,
        extraer_texto_ocr: Callable[[bytes], str | ResultadoOcr] | None = None,
        extraer_documento_ocr: Callable[[bytes], ResultadoOcr | None] | None = None,
    ) -> None:
        self._extraer_texto_ocr = extraer_texto_ocr
        self._extraer_documento_ocr = extraer_documento_ocr

    def _obtener_texto_con_metodo(self, contenido_pdf: bytes) -> tuple[str, MetodoExtraccion, float | None]:
        texto_nativo = _extraer_texto_desde_bytes(contenido_pdf)
        if self._extraer_documento_ocr is not None:
            reconocido = self._extraer_documento_ocr(contenido_pdf)
            if reconocido is None:
                return texto_nativo, "texto_nativo", None
            return reconocido.texto, "ocr", reconocido.confianza_media
        if not texto_nativo_es_insuficiente(texto_nativo):
            return texto_nativo, "texto_nativo", None
        if self._extraer_texto_ocr is None:
            # Fallback apagado: se conserva el comportamiento anterior. Un PDF sin ningún texto se rechaza con este
            # mismo mensaje (que antes lanzaba `_extraer_texto_desde_bytes`); uno con poco texto se sigue parseando.
            if not texto_nativo.strip():
                raise FacturaDistribuidoraIlegibleError("El PDF no contiene texto extraíble.")
            return texto_nativo, "texto_nativo", None
        # Solo se registra la cantidad de caracteres: el texto puede tener datos privados.
        logger.info("Texto nativo insuficiente (%d caracteres): se recurre al OCR.", len(texto_nativo.strip()))
        reconocido = self._extraer_texto_ocr(contenido_pdf)
        if isinstance(reconocido, ResultadoOcr):
            return reconocido.texto, "ocr", reconocido.confianza_media
        return reconocido, "ocr", None

    def _obtener_texto(self, contenido_pdf: bytes) -> str:
        """Devuelve texto str-compatible con su origen para que extraer conserve las sobrescrituras."""
        texto, metodo, confianza = self._obtener_texto_con_metodo(contenido_pdf)
        return _TextoConMetodo(texto, metodo, confianza)

    def extraer(self, contenido_pdf: bytes) -> FacturaParseadaDTO:
        texto = self._obtener_texto(contenido_pdf)
        metodo_extraccion = texto.metodo_extraccion if isinstance(texto, _TextoConMetodo) else None
        confianza_media_ocr = texto.confianza_media_ocr if isinstance(texto, _TextoConMetodo) else None
        distribuidora = self._validar_distribuidora(texto)

        periodo, contratada_punta, contratada_fp = self._extraer_periodo_y_potencias(texto)
        adquirida_punta, adquirida_fp = self._extraer_potencias_registradas(texto)
        numero_factura, tarifa, dias = self._extraer_datos_factura(texto)
        importe_total = self._extraer_total_a_pagar(texto)
        energia = _energia_registrada(texto, "PDF recibido en memoria")
        importe_potencia, importe_neto, importe_impuestos = _extraer_importes_edelap(texto)
        cos_phi = _cos_phi_desde_energia(
            energia.total_kwh, energia.reactiva_punta_kvarh, energia.reactiva_resto_kvarh, energia.reactiva_valle_kvarh
        )
        titular = re.search(r"EMPRESA DISTRIBUIDORA LA PLATA S\.A\.\s*\r?\n([^\r\n]+)", texto)
        nir = re.search(r"NIR\s*:?[ \t]*(\d+)[ -]+(\d+)[ -]+(\d+)(?:[ -]+\d{2}/\d{2}/\d{4})?", texto)
        cesp = re.search(r"N[ºo°]\s*CESP:\s*(\d+)", texto)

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
            cos_phi=cos_phi,
            titular_suministro=titular.group(1).strip() if titular else None,
            numero_suministro="-".join(nir.groups()) if nir else None,
            numero_cesp=cesp.group(1) if cesp else None,
            recargo_exceso_potencia_ars=_extraer_exceso_potencia_edelap(texto),
            importe_potencia_ars=importe_potencia,
            importe_neto_ars=importe_neto,
            importe_impuestos_ars=importe_impuestos,
            total_a_pagar_ars=importe_total,
            metodo_extraccion=metodo_extraccion,
            confianza_media_ocr=confianza_media_ocr,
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


def _cos_phi_desde_energia(
    activa_kwh: float | None,
    reactiva_punta_kvarh: float | None,
    reactiva_resto_kvarh: float | None,
    reactiva_valle_kvarh: float | None,
) -> float | None:
    """Deriva cos φ agregado solo cuando la factura aporta energía activa y las tres franjas reactivas."""
    reactiva = (reactiva_punta_kvarh, reactiva_resto_kvarh, reactiva_valle_kvarh)
    if activa_kwh is None or activa_kwh <= 0 or any(valor is None for valor in reactiva):
        return None
    reactiva_total = sum(valor for valor in reactiva if valor is not None)
    return activa_kwh / (activa_kwh**2 + reactiva_total**2) ** 0.5
