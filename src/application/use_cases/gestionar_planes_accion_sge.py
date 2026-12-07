"""src/application/use_cases/gestionar_planes_accion_sge.py — Casos de uso PDCA (ISO 50001 §6.2 / #343)."""

import uuid
from datetime import datetime, timezone

from src.application.dtos.plan_accion_dto import (
    ActualizarEstadoPlanAccionRequestDTO,
    ActualizarHitoPlanRequestDTO,
    CrearPlanAccionRequestDTO,
    PlanAccionResponseDTO,
)
from src.application.mappers.plan_accion_mapper import plan_accion_to_dto
from src.domain.sge.exceptions import PlanAccionNoEncontradoError
from src.domain.sge.plan_accion import ESTADOS_PLAN_VALIDOS, HitoPlanAccion, PlanAccionEnergetico
from src.domain.sge.ports import RepositorioPlanesAccionSgePort
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.ports import RepositorioOrganizacionesPort


def _resolver_organizacion_planta(repo_org: RepositorioOrganizacionesPort, planta_id: str) -> str:
    planta = repo_org.obtener_planta_por_id(planta_id)
    if planta is None:
        raise PlantaNoEncontradaError(f"Planta '{planta_id}' no encontrada.")
    return planta.organizacion_id


class CrearPlanAccionUseCase:
    """Da de alta un plan de acción energético en estado inicial PROPUESTO."""

    def __init__(
        self,
        repo_planes: RepositorioPlanesAccionSgePort,
        repo_org: RepositorioOrganizacionesPort,
    ) -> None:
        self._repo_planes = repo_planes
        self._repo_org = repo_org

    def ejecutar(self, planta_id: str, dto: CrearPlanAccionRequestDTO) -> PlanAccionResponseDTO:
        org_id = _resolver_organizacion_planta(self._repo_org, planta_id)
        ahora = datetime.now(timezone.utc)
        hitos = tuple(
            HitoPlanAccion(
                id=str(uuid.uuid4()),
                titulo=h.titulo,
                completado=False,
                fecha_objetivo=h.fecha_objetivo,
            )
            for h in dto.hitos
        )
        plan = PlanAccionEnergetico(
            id=str(uuid.uuid4()),
            planta_id=planta_id,
            organizacion_id=org_id,
            titulo=dto.titulo,
            descripcion=dto.descripcion,
            meta_ahorro_kwh=dto.meta_ahorro_kwh,
            responsable=dto.responsable,
            fecha_inicio=dto.fecha_inicio,
            fecha_objetivo=dto.fecha_objetivo,
            estado="PROPUESTO",
            hitos=hitos,
            creado_en=ahora,
            actualizado_en=ahora,
        )
        guardado = self._repo_planes.guardar(plan)
        return plan_accion_to_dto(guardado)


class ActualizarEstadoPlanAccionUseCase:
    """Transiciona un plan de acción dentro del ciclo PDCA."""

    def __init__(self, repo_planes: RepositorioPlanesAccionSgePort) -> None:
        self._repo_planes = repo_planes

    def ejecutar(
        self,
        planta_id: str,
        plan_id: str,
        dto: ActualizarEstadoPlanAccionRequestDTO,
    ) -> PlanAccionResponseDTO:
        plan = self._repo_planes.obtener_por_id(plan_id)
        if plan is None or plan.planta_id != planta_id:
            raise PlanAccionNoEncontradoError(f"Plan de acción '{plan_id}' no encontrado en la planta.")
        actualizado = plan.transicionar_a(
            nuevo_estado=dto.estado,
            ahora=datetime.now(timezone.utc),
            ahorro_verificado_kwh=dto.ahorro_verificado_kwh,
        )
        guardado = self._repo_planes.guardar(actualizado)
        return plan_accion_to_dto(guardado)


class ActualizarHitoPlanAccionUseCase:
    """Marca o desmarca un hito verificable de un plan de acción."""

    def __init__(self, repo_planes: RepositorioPlanesAccionSgePort) -> None:
        self._repo_planes = repo_planes

    def ejecutar(
        self,
        planta_id: str,
        plan_id: str,
        hito_id: str,
        dto: ActualizarHitoPlanRequestDTO,
    ) -> PlanAccionResponseDTO:
        plan = self._repo_planes.obtener_por_id(plan_id)
        if plan is None or plan.planta_id != planta_id:
            raise PlanAccionNoEncontradoError(f"Plan de acción '{plan_id}' no encontrado en la planta.")
        actualizado = plan.actualizar_hito(hito_id=hito_id, completado=dto.completado, ahora=datetime.now(timezone.utc))
        guardado = self._repo_planes.guardar(actualizado)
        return plan_accion_to_dto(guardado)


class ListarPlanesAccionPorPlantaUseCase:
    """Lista los planes de acción energéticos de una planta."""

    def __init__(self, repo_planes: RepositorioPlanesAccionSgePort) -> None:
        self._repo_planes = repo_planes

    def ejecutar(self, planta_id: str, estado: str | None = None) -> list[PlanAccionResponseDTO]:
        if estado is not None and estado not in ESTADOS_PLAN_VALIDOS:
            return []
        planes = self._repo_planes.listar_por_planta(planta_id, estado=estado)
        return [plan_accion_to_dto(p) for p in planes]
