"""src/application/mappers/plan_accion_mapper.py — Mappers para PlanAccionEnergetico."""

from src.application.dtos.plan_accion_dto import HitoPlanAccionResponseDTO, PlanAccionResponseDTO
from src.domain.sge.plan_accion import HitoPlanAccion, PlanAccionEnergetico


def hito_to_dto(hito: HitoPlanAccion) -> HitoPlanAccionResponseDTO:
    return HitoPlanAccionResponseDTO(
        id=hito.id,
        titulo=hito.titulo,
        completado=hito.completado,
        fechaObjetivo=hito.fecha_objetivo.isoformat() if hito.fecha_objetivo else None,
        completadoEn=hito.completado_en.isoformat() if hito.completado_en else None,
    )


def plan_accion_to_dto(plan: PlanAccionEnergetico) -> PlanAccionResponseDTO:
    return PlanAccionResponseDTO(
        id=plan.id,
        plantaId=plan.planta_id,
        organizacionId=plan.organizacion_id,
        titulo=plan.titulo,
        descripcion=plan.descripcion,
        metaAhorroKwh=plan.meta_ahorro_kwh,
        responsable=plan.responsable,
        fechaInicio=plan.fecha_inicio.isoformat() if plan.fecha_inicio else None,
        fechaObjetivo=plan.fecha_objetivo.isoformat() if plan.fecha_objetivo else None,
        estado=plan.estado,
        hitos=[hito_to_dto(h) for h in plan.hitos],
        ahorroVerificadoKwh=plan.ahorro_verificado_kwh,
        creadoEn=plan.creado_en.isoformat(),
        actualizadoEn=plan.actualizado_en.isoformat(),
    )
