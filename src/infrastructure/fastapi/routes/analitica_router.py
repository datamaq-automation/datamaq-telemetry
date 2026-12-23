# src/infrastructure/fastapi/routes/analitica_router.py
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.application.dtos.analitica_dto import (
    AnaliticaBancoCapacitoresPlantaDTO,
    AnaliticaPenalizacionesPlantaDTO,
    OptimizacionCSCResponseDTO,
)
from src.application.dtos.fastmcp_dto import ReporteConsumoPeriodoResponseDTO
from src.application.use_cases.consultar_analitica_planta import (
    ConsultarAnaliticaPlantaUseCase,
)
from src.application.use_cases.recomendar_capacidad_convenida import (
    RecomendarCapacidadConvenidaUseCase,
)
from src.application.use_cases.reportar_consumo_periodo import (
    ReportarConsumoPeriodoUseCase,
)
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.infrastructure.fastapi.acceso_costos import (
    MOTIVO_IMPORTE_RESERVADO,
    VeCostos,
    requiere_permiso_costos,
    sin_importes,
)
from src.infrastructure.fastapi.dependencies import (
    get_consultar_analitica_planta_use_case,
    get_recomendar_capacidad_convenida_use_case,
    get_reportar_consumo_periodo_use_case,
    get_usuario_actual,
)
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.settings.logger import get_logger

router = APIRouter(prefix="/api/v1/analitica", tags=["Analítica SSOT de Planta"])
logger = get_logger("analitica")
_ERROR_INTERNO = "Ocurrió un error interno en el servidor"


def _penalizaciones_sin_importe(resultado: AnaliticaPenalizacionesPlantaDTO) -> AnaliticaPenalizacionesPlantaDTO:
    """Conserva horas e intervalos con bajo FP. Por período de facturación el importe es el único dato: no disponible."""
    if resultado.penalizacion_estimada_ars is None:
        return resultado
    return sin_importes(resultado).model_copy(
        update={
            "disponible": resultado.disponible and resultado.periodo_facturacion is None,
            "motivo_no_disponible": MOTIVO_IMPORTE_RESERVADO,
        }
    )


@router.get(
    "/banco-capacitores/planta",
    dependencies=[Depends(resolver_planta_permitida)],
    response_model=AnaliticaBancoCapacitoresPlantaDTO,
    status_code=status.HTTP_200_OK,
    summary="Obtener analítica SSOT de banco de capacitores (histórico real 30 días)",
)
def obtener_banco_capacitores_planta(
    planta_id: str = Query(..., description="ID de la planta industrial"),
    periodo_dias: int = Query(
        default=30, ge=7, le=60, description="Ventana de análisis en días (rango 7-60, ISO 50001: mínimo 30)"
    ),
    user_claims: Annotated[dict[str, Any] | None, Depends(get_usuario_actual)] = None,
    use_case: Annotated[
        ConsultarAnaliticaPlantaUseCase | None, Depends(get_consultar_analitica_planta_use_case)
    ] = None,
) -> AnaliticaBancoCapacitoresPlantaDTO:
    if use_case is None:
        logger.error("analitica_use_case_no_inyectado", ruta="banco_capacitores", planta_id=planta_id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERROR_INTERNO)

    try:
        return use_case.obtener_banco_capacitores(planta_id=planta_id, periodo_dias=periodo_dias)
    except Exception as err:
        logger.error("analitica_error_banco_capacitores", exc_info=True, planta_id=planta_id, error=str(err))
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERROR_INTERNO) from err


@router.get(
    "/penalizaciones/planta",
    dependencies=[Depends(resolver_planta_permitida)],
    response_model=AnaliticaPenalizacionesPlantaDTO,
    status_code=status.HTTP_200_OK,
    summary="Obtener acumulado SSOT de penalizaciones por bajo FP",
)
def obtener_penalizaciones_planta(
    ve_costos: VeCostos,
    planta_id: str = Query(..., description="ID de la planta industrial"),
    periodo_dias: int = Query(7, ge=1, le=30, description="Ventana de análisis en días"),
    periodo_facturacion: str | None = Query(
        None,
        pattern=r"^\d{4}-\d{2}$",
        description="Período de facturación AAAA-MM. Si se indica, la cifra sale de esa factura",
    ),
    user_claims: Annotated[dict[str, Any] | None, Depends(get_usuario_actual)] = None,
    use_case: Annotated[
        ConsultarAnaliticaPlantaUseCase | None, Depends(get_consultar_analitica_planta_use_case)
    ] = None,
) -> AnaliticaPenalizacionesPlantaDTO:
    if use_case is None:
        logger.error("analitica_use_case_no_inyectado", ruta="penalizaciones", planta_id=planta_id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERROR_INTERNO)

    try:
        resultado = use_case.obtener_penalizaciones(
            planta_id=planta_id, periodo_dias=periodo_dias, periodo_facturacion=periodo_facturacion
        )
        return resultado if ve_costos else _penalizaciones_sin_importe(resultado)
    except Exception as err:
        logger.error("analitica_error_penalizaciones", exc_info=True, planta_id=planta_id, error=str(err))
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERROR_INTERNO) from err


@router.get(
    "/optimizacion-csc/{planta_id}",
    dependencies=[Depends(resolver_planta_permitida), Depends(requiere_permiso_costos)],
    response_model=OptimizacionCSCResponseDTO,
    status_code=status.HTTP_200_OK,
    summary="Recomendación determinista de Capacidad de Suministro Convenida (CSC) y ahorro estimado",
)
def obtener_optimizacion_csc(
    planta_id: str,
    user_claims: Annotated[dict[str, Any] | None, Depends(get_usuario_actual)] = None,
    use_case: Annotated[
        RecomendarCapacidadConvenidaUseCase | None,
        Depends(get_recomendar_capacidad_convenida_use_case),
    ] = None,
) -> OptimizacionCSCResponseDTO:
    if use_case is None:
        logger.error("analitica_use_case_no_inyectado", ruta="optimizacion_csc", planta_id=planta_id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERROR_INTERNO)

    try:
        return use_case.ejecutar(planta_id=planta_id)
    except PlantaNoEncontradaError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err
    except Exception as err:
        logger.error("analitica_error_optimizacion_csc", exc_info=True, planta_id=planta_id, error=str(err))
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERROR_INTERNO) from err


@router.get(
    "/consumo-periodo/{planta_id}",
    dependencies=[Depends(resolver_planta_permitida)],
    response_model=ReporteConsumoPeriodoResponseDTO,
    status_code=status.HTTP_200_OK,
    summary="Reporte consolidado de consumo energético y segregación por franjas horarias",
)
def obtener_consumo_periodo(
    planta_id: str,
    desde: datetime | None = Query(None, description="Fecha/hora de inicio en formato ISO 8601 (UTC)"),
    hasta: datetime | None = Query(None, description="Fecha/hora de fin en formato ISO 8601 (UTC)"),
    dias: int | None = Query(None, ge=1, le=365, description="Ventana de días hacia atrás si no se indica desde"),
    user_claims: Annotated[dict[str, Any] | None, Depends(get_usuario_actual)] = None,
    use_case: Annotated[
        ReportarConsumoPeriodoUseCase | None,
        Depends(get_reportar_consumo_periodo_use_case),
    ] = None,
) -> ReporteConsumoPeriodoResponseDTO:
    if use_case is None:
        logger.error("analitica_use_case_no_inyectado", ruta="consumo_periodo", planta_id=planta_id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERROR_INTERNO)

    if desde is not None and hasta is not None:
        if (hasta - desde).total_seconds() > 365 * 86400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El rango temporal entre 'desde' y 'hasta' no puede superar 365 días.",
            )
        if desde > hasta:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="'desde' no puede ser posterior a 'hasta'.",
            )

    try:
        return use_case.ejecutar(planta_id=planta_id, periodo_desde=desde, periodo_hasta=hasta, dias=dias)
    except PlantaNoEncontradaError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err
    except Exception as err:
        logger.error("analitica_error_consumo_periodo", exc_info=True, planta_id=planta_id, error=str(err))
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERROR_INTERNO) from err
