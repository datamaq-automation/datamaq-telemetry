# src/infrastructure/fastapi/routes/facturas_router.py
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from starlette.concurrency import run_in_threadpool

from src.application.dtos.factura_dtos import (
    DiagnosticoFacturaDTO,
    FacturaParseadaDTO,
)
from src.application.use_cases.generar_diagnostico_factura import (
    GenerarDiagnosticoFacturaUseCase,
)
from src.application.use_cases.parsear_factura_pdf import ParsearFacturaPdfUseCase
from src.domain.telemetria.exceptions import (
    FacturaDistribuidoraIlegibleError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
)
from src.infrastructure.fastapi.acceso_costos import requiere_permiso_costos
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.error_handler import manejar_error_http
from src.infrastructure.ocr.texto_pdf_escaneado import crear_extractor_pdf_escaneado
from src.infrastructure.pdfplumber.extractor_factura_en_memoria import (
    ExtractorFacturaEnMemoria,
)
from src.infrastructure.settings.config import Settings, get_settings

# Autenticación a nivel del router: ambos endpoints exigen usuario autenticado. No se pide rol de
# escritura porque son stateless (no persisten nada). El parseo con OCR consume CPU: sin login sería
# una superficie de abuso.
router = APIRouter(
    prefix="/api/v1/facturas",
    tags=["Facturas"],
    dependencies=[Depends(get_usuario_actual), Depends(requiere_permiso_costos)],
)

MAX_TAMANO_PDF_BYTES = 10 * 1024 * 1024


def get_parsear_factura_pdf_use_case(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ParsearFacturaPdfUseCase:
    """Arma el caso de uso. El fallback OCR solo se conecta si `OCR_FALLBACK_HABILITADO` está activo (por defecto no).

    Con el fallback encendido, el OCR corre con un tope de `OCR_MAX_CONCURRENTES` simultáneos: pasado el tope, la
    solicitud falla al instante con `OcrNoDisponibleError` (503), sin cola.
    """
    extraer_texto_ocr = (
        crear_extractor_pdf_escaneado(settings.OCR_MAX_CONCURRENTES, detallado=True)
        if settings.OCR_FALLBACK_HABILITADO
        else None
    )
    return ParsearFacturaPdfUseCase(ExtractorFacturaEnMemoria(extraer_texto_ocr))


def get_generar_diagnostico_factura_use_case() -> GenerarDiagnosticoFacturaUseCase:
    return GenerarDiagnosticoFacturaUseCase()


@router.post(
    "/parsear-pdf",
    response_model=FacturaParseadaDTO,
    status_code=status.HTTP_200_OK,
)
async def parsear_pdf(
    file: Annotated[UploadFile, File(...)],
    use_case: Annotated[
        ParsearFacturaPdfUseCase,
        Depends(get_parsear_factura_pdf_use_case),
    ],
) -> FacturaParseadaDTO:
    if file.content_type != "application/pdf":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="El archivo debe ser un PDF.",
        )

    contenido = await file.read(MAX_TAMANO_PDF_BYTES + 1)
    await file.close()

    if not contenido:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo PDF está vacío.",
        )

    if len(contenido) > MAX_TAMANO_PDF_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="El PDF supera el tamaño máximo permitido de 10 MiB.",
        )

    # El parseo es síncrono y pesado (pdfplumber, y el OCR cuando se integre): fuera del event loop.
    try:
        return await run_in_threadpool(use_case.ejecutar, contenido)
    except (FacturaDistribuidoraIlegibleError, OcrNoDisponibleError, OcrTiempoExcedidoError) as exc:
        manejar_error_http(exc)


@router.post(
    "/generar-informe",
    response_model=DiagnosticoFacturaDTO,
    status_code=status.HTTP_200_OK,
)
def generar_informe(
    factura: FacturaParseadaDTO,
    use_case: Annotated[
        GenerarDiagnosticoFacturaUseCase,
        Depends(get_generar_diagnostico_factura_use_case),
    ],
) -> DiagnosticoFacturaDTO:
    return use_case.ejecutar(factura)
