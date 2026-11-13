from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError


class ParsearFacturaPdfUseCase:
    """Coordina la extracción de datos de una factura PDF en memoria."""

    def __init__(self, extractor) -> None:
        self._extractor = extractor

    def ejecutar(self, contenido_pdf: bytes) -> FacturaParseadaDTO:
        if not contenido_pdf:
            raise FacturaDistribuidoraIlegibleError("El archivo PDF está vacío.")

        datos = self._extractor.extraer(contenido_pdf)

        if isinstance(datos, FacturaParseadaDTO):
            return datos

        return FacturaParseadaDTO.model_validate(datos)
