"""src/infrastructure/fastapi/routes/sge_planes_router.py — Endpoints PDCA de Planes de Acción SGE (#343)."""

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from src.application.dtos.plan_accion_dto import (
    ActualizarEstadoPlanAccionRequestDTO,
    ActualizarHitoPlanRequestDTO,
    CrearPlanAccionRequestDTO,
    EstadoPlanAccionDTO,
    PlanAccionResponseDTO,
)
from src.application.dtos.reporte_ejecutivo_sge_dto import ReporteEjecutivoIso50001DTO
from src.application.use_cases.calcular_produccion_automate import CalcularProduccionAutomateUseCase
from src.application.use_cases.generar_reporte_ejecutivo_sge import GenerarReporteEjecutivoIso50001UseCase
from src.application.use_cases.gestionar_planes_accion_sge import (
    ActualizarEstadoPlanAccionUseCase,
    ActualizarHitoPlanAccionUseCase,
    CrearPlanAccionUseCase,
    ListarPlanesAccionPorPlantaUseCase,
)
from src.domain.auth.rbac import POLITICA_ESCRITURA_SGE, evaluar_acceso
from src.domain.sge.ports import RepositorioPlanesAccionSgePort
from src.domain.telemetria.ports import (
    RepositorioDispositivosPort,
    RepositorioOrganizacionesPort,
    RepositorioTelemetriaPort,
)
from src.infrastructure.fastapi.dependencies import (
    get_dispositivos_repository,
    get_repositorio_telemetria,
    get_usuario_actual,
)
from src.infrastructure.fastapi.dependencies_produccion import get_calculo_produccion
from src.infrastructure.fastapi.dependencies_sge import (
    get_planes_accion_sge_repository,
)
from src.infrastructure.fastapi.error_handler import manejar_error_http
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.fastapi.routes.sge_router import get_organizaciones_repository
from src.infrastructure.pdf.generador_reporte_iso50001 import generar_pdf_reporte_iso50001
from src.infrastructure.settings.config import get_settings


def _exigir_rol_escritura_sge(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if get_settings().AUTH_REQUIRED and not evaluar_acceso(claims, POLITICA_ESCRITURA_SGE):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="permiso_insuficiente")
    return claims


router = APIRouter(
    prefix="/api/v1/sge",
    tags=["SGE - ISO 50001"],
    dependencies=[Depends(get_usuario_actual)],
)


@router.get(
    "/plantas/{planta_id}/planes-accion",
    dependencies=[Depends(resolver_planta_permitida)],
    response_model=list[PlanAccionResponseDTO],
    response_model_by_alias=True,
    summary="Listar planes de acción energéticos de una planta (ISO 50001 §6.2)",
)
def listar_planes_accion(
    planta_id: str,
    repo_planes: Annotated[RepositorioPlanesAccionSgePort, Depends(get_planes_accion_sge_repository)],
    estado: EstadoPlanAccionDTO | None = Query(default=None, description="Filtrar por estado PDCA"),
) -> list[PlanAccionResponseDTO]:
    try:
        return ListarPlanesAccionPorPlantaUseCase(repo_planes).ejecutar(planta_id, estado=estado)
    except Exception as exc:
        raise manejar_error_http(exc) from exc


@router.post(
    "/plantas/{planta_id}/planes-accion",
    dependencies=[Depends(resolver_planta_permitida), Depends(_exigir_rol_escritura_sge)],
    response_model=PlanAccionResponseDTO,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
    summary="Crear un plan de acción energético en estado PROPUESTO (ISO 50001 §6.2)",
)
def crear_plan_accion(
    planta_id: str,
    dto: CrearPlanAccionRequestDTO,
    repo_planes: Annotated[RepositorioPlanesAccionSgePort, Depends(get_planes_accion_sge_repository)],
    repo_org: Annotated[RepositorioOrganizacionesPort, Depends(get_organizaciones_repository)],
) -> PlanAccionResponseDTO:
    try:
        return CrearPlanAccionUseCase(repo_planes, repo_org).ejecutar(planta_id, dto)
    except Exception as exc:
        raise manejar_error_http(exc) from exc


@router.patch(
    "/plantas/{planta_id}/planes-accion/{plan_id}/estado",
    dependencies=[Depends(resolver_planta_permitida), Depends(_exigir_rol_escritura_sge)],
    response_model=PlanAccionResponseDTO,
    response_model_by_alias=True,
    summary="Transicionar el estado PDCA de un plan de acción energético",
)
def actualizar_estado_plan_accion(
    planta_id: str,
    plan_id: str,
    dto: ActualizarEstadoPlanAccionRequestDTO,
    repo_planes: Annotated[RepositorioPlanesAccionSgePort, Depends(get_planes_accion_sge_repository)],
) -> PlanAccionResponseDTO:
    try:
        return ActualizarEstadoPlanAccionUseCase(repo_planes).ejecutar(planta_id, plan_id, dto)
    except Exception as exc:
        raise manejar_error_http(exc) from exc


@router.patch(
    "/plantas/{planta_id}/planes-accion/{plan_id}/hitos/{hito_id}",
    dependencies=[Depends(resolver_planta_permitida), Depends(_exigir_rol_escritura_sge)],
    response_model=PlanAccionResponseDTO,
    response_model_by_alias=True,
    summary="Actualizar estado de completitud de un hito de plan de acción",
)
def actualizar_hito_plan_accion(
    planta_id: str,
    plan_id: str,
    hito_id: str,
    dto: ActualizarHitoPlanRequestDTO,
    repo_planes: Annotated[RepositorioPlanesAccionSgePort, Depends(get_planes_accion_sge_repository)],
) -> PlanAccionResponseDTO:
    try:
        return ActualizarHitoPlanAccionUseCase(repo_planes).ejecutar(planta_id, plan_id, hito_id, dto)
    except Exception as exc:
        raise manejar_error_http(exc) from exc


@router.get(
    "/plantas/{planta_id}/reporte-ejecutivo",
    dependencies=[Depends(resolver_planta_permitida)],
    response_model=ReporteEjecutivoIso50001DTO,
    response_model_by_alias=True,
    summary="Generar reporte ejecutivo ISO 50001 exportable en JSON o PDF (#344)",
)
def obtener_reporte_ejecutivo_iso50001(
    planta_id: str,
    repo_planes: Annotated[RepositorioPlanesAccionSgePort, Depends(get_planes_accion_sge_repository)],
    repo_org: Annotated[RepositorioOrganizacionesPort, Depends(get_organizaciones_repository)],
    repo_telemetria: Annotated[RepositorioTelemetriaPort, Depends(get_repositorio_telemetria)],
    repo_dispositivos: Annotated[RepositorioDispositivosPort, Depends(get_dispositivos_repository)],
    produccion: Annotated[CalcularProduccionAutomateUseCase, Depends(get_calculo_produccion)],
    formato: Literal["json", "pdf"] = Query(default="json", description="Formato de exportación: json o pdf"),
    unidades_producidas: float | None = Query(
        default=None, ge=0.0, description="Unidades producidas en el período (opcional; usa Automate si existe)"
    ),
    horas_periodo: float | None = Query(
        default=None, gt=0.0, description="Duración del período en horas (opcional; derivado de desde/hasta)"
    ),
    energia_real_kwh: float | None = Query(
        default=None, ge=0.0, description="Energía activa real consumida (kWh; opcional, usa telemetry_energy)"
    ),
    linea_base_id: str | None = Query(default=None, description="Identificador de EnB congelada (opcional)"),
    desde: datetime | None = Query(default=None, description="Inicio de ventana ISO 8601 (UTC)"),
    hasta: datetime | None = Query(default=None, description="Fin de ventana ISO 8601 (UTC)"),
) -> ReporteEjecutivoIso50001DTO | Response:
    try:
        reporte = GenerarReporteEjecutivoIso50001UseCase(
            repo_org,
            repo_planes,
            repo_telemetria=repo_telemetria,
            repo_dispositivos=repo_dispositivos,
            produccion=produccion,
        ).ejecutar(
            planta_id=planta_id,
            unidades_producidas=unidades_producidas,
            horas_periodo=horas_periodo,
            energia_real_kwh=energia_real_kwh,
            linea_base_id=linea_base_id,
            desde=desde,
            hasta=hasta,
        )
        if formato == "pdf":
            pdf_bytes = generar_pdf_reporte_iso50001(reporte)
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename="reporte-iso50001-{planta_id}.pdf"'},
            )
        return reporte
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    except Exception as exc:
        raise manejar_error_http(exc) from exc
