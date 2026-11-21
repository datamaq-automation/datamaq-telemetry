# src/application/use_cases/parsear_factura_pdf.py

from typing import Protocol

import structlog

from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError

logger = structlog.get_logger("facturas_parser")

ADVERTENCIA_CONFIRMACION_HUMANA_OCR = (
    "Extracción asistida por OCR (escaneo/foto): validación y confirmación humana "
    "obligatoria campo por campo antes de persistir."
)


class ExtractorFacturaPdf(Protocol):
    """Contrato del extractor de facturas PDF."""

    def extraer(self, contenido_pdf: bytes) -> FacturaParseadaDTO | dict[str, object]: ...


class ParsearFacturaPdfUseCase:
    """Coordina la extracción de datos de una factura PDF en memoria con fallback OCR."""

    def __init__(
        self,
        extractor: ExtractorFacturaPdf,
        extractor_ocr: ExtractorFacturaPdf | None = None,
    ) -> None:
        self._extractor = extractor
        self._extractor_ocr = extractor_ocr

    def ejecutar(self, contenido_pdf: bytes) -> FacturaParseadaDTO:
        if not contenido_pdf:
            raise FacturaDistribuidoraIlegibleError("El archivo PDF está vacío.")

        try:
            datos = self._extractor.extraer(contenido_pdf)
            dto = datos if isinstance(datos, FacturaParseadaDTO) else FacturaParseadaDTO.model_validate(datos)

            # Si el resultado del extractor nativo es insuficiente, activar OCR
            if self._extractor_ocr and self._resultado_es_insuficiente(dto):
                logger.info("resultado_nativo_insuficiente_activando_ocr")
                return self._ejecutar_fallback_ocr(contenido_pdf)

            # Si es extracción nativa exitosa, asegurar su origen
            if not dto.origen_extraccion:
                return dto.model_copy(update={"origen_extraccion": "nativo"})
            return dto
        except FacturaDistribuidoraIlegibleError as exc:
            if self._extractor_ocr:
                logger.info("extraccion_nativa_fallo_activando_ocr", motivo=str(exc))
                return self._ejecutar_fallback_ocr(contenido_pdf)
            raise

    def _resultado_es_insuficiente(self, dto: FacturaParseadaDTO) -> bool:
        """Determina si los campos mínimos están ausentes debido a un escaneo/foto."""
        return (
            dto.distribuidora in ("DESCONOCIDA", "", "GENERICA")
            and dto.total_a_pagar_ars == 0.0
            and dto.potencia_contratada_punta_kw is None
            and dto.energia_registrada_activa_kwh is None
        )

    def _ejecutar_fallback_ocr(self, contenido_pdf: bytes) -> FacturaParseadaDTO:
        assert self._extractor_ocr is not None
        datos_ocr = self._extractor_ocr.extraer(contenido_pdf)
        dto_ocr = (
            datos_ocr if isinstance(datos_ocr, FacturaParseadaDTO) else FacturaParseadaDTO.model_validate(datos_ocr)
        )

        return dto_ocr.model_copy(
            update={
                "origen_extraccion": "ocr",
                "advertencia": ADVERTENCIA_CONFIRMACION_HUMANA_OCR,
            }
        )
