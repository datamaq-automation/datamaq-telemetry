"""src/infrastructure/fastapi/routes/sge_planes_router.py — Endpoints PDCA de Planes de Acción SGE (#343)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.application.dtos.plan_accion_dto import (
    ActualizarEstadoPlanAccionRequestDTO,
    ActualizarHitoPlanRequestDTO,
    CrearPlanAccionRequestDTO,
    EstadoPlanAccionDTO,
    PlanAccionResponseDTO,
)
from src.application.use_cases.gestionar_planes_accion_sge import (
    ActualizarEstadoPlanAccionUseCase,
    ActualizarHitoPlanAccionUseCase,
    CrearPlanAccionUseCase,
    ListarPlanesAccionPorPlantaUseCase,
)
from src.domain.sge.ports import RepositorioPlanesAccionSgePort
from src.domain.telemetria.ports import RepositorioOrganizacionesPort
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.dependencies_sge import get_planes_accion_sge_repository
from src.infrastructure.fastapi.error_handler import manejar_error_http
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.fastapi.routes.sge_router import get_organizaciones_repository
from src.infrastructure.settings.config import get_settings


def _exigir_rol_escritura_sge(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if get_settings().AUTH_REQUIRED and claims.get("rol") in ("invitado", "invitado_global"):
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
