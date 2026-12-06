"""src/infrastructure/sqlalchemy/repositories/planes_accion_sge_repository.py."""

from datetime import date, datetime, timezone
from typing import Any, cast

from sqlalchemy.orm import Session

from src.domain.sge.plan_accion import EstadoPlanAccion, HitoPlanAccion, PlanAccionEnergetico
from src.domain.sge.ports import RepositorioPlanesAccionSgePort
from src.infrastructure.sqlalchemy.models_sge import PlanAccionEnergeticoModel


def _serializar_hitos(hitos: tuple[HitoPlanAccion, ...]) -> list[dict[str, Any]]:
    return [
        {
            "id": h.id,
            "titulo": h.titulo,
            "completado": h.completado,
            "fecha_objetivo": h.fecha_objetivo.isoformat() if h.fecha_objetivo else None,
            "completado_en": h.completado_en.isoformat() if h.completado_en else None,
        }
        for h in hitos
    ]


def _deserializar_hitos(raw: list[dict[str, Any]] | None) -> tuple[HitoPlanAccion, ...]:
    if not raw:
        return ()
    res: list[HitoPlanAccion] = []
    for item in raw:
        f_obj = date.fromisoformat(item["fecha_objetivo"]) if item.get("fecha_objetivo") else None
        comp_en = datetime.fromisoformat(item["completado_en"]) if item.get("completado_en") else None
        res.append(
            HitoPlanAccion(
                id=str(item["id"]),
                titulo=str(item["titulo"]),
                completado=bool(item.get("completado", False)),
                fecha_objetivo=f_obj,
                completado_en=comp_en,
            )
        )
    return tuple(res)


def _normalizar_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


class MySQLPlanesAccionSgeRepository(RepositorioPlanesAccionSgePort):
    """Implementación SQLAlchemy del repositorio de planes de acción energéticos."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def _to_entity(self, model: PlanAccionEnergeticoModel) -> PlanAccionEnergetico:
        return PlanAccionEnergetico(
            id=model.id,
            planta_id=model.planta_id,
            organizacion_id=model.organizacion_id,
            titulo=model.titulo,
            descripcion=model.descripcion,
            meta_ahorro_kwh=float(model.meta_ahorro_kwh),
            responsable=model.responsable,
            fecha_inicio=model.fecha_inicio,
            fecha_objetivo=model.fecha_objetivo,
            estado=cast(EstadoPlanAccion, model.estado),
            hitos=_deserializar_hitos(model.hitos_json),
            ahorro_verificado_kwh=float(model.ahorro_verificado_kwh)
            if model.ahorro_verificado_kwh is not None
            else None,
            creado_en=_normalizar_utc(model.creado_en),
            actualizado_en=_normalizar_utc(model.actualizado_en),
        )

    def guardar(self, plan: PlanAccionEnergetico) -> PlanAccionEnergetico:
        existente = self._db.query(PlanAccionEnergeticoModel).filter(PlanAccionEnergeticoModel.id == plan.id).first()
        hitos_serializados = _serializar_hitos(plan.hitos)
        if existente is None:
            modelo = PlanAccionEnergeticoModel(
                id=plan.id,
                planta_id=plan.planta_id,
                organizacion_id=plan.organizacion_id,
                titulo=plan.titulo,
                descripcion=plan.descripcion,
                meta_ahorro_kwh=plan.meta_ahorro_kwh,
                responsable=plan.responsable,
                fecha_inicio=plan.fecha_inicio,
                fecha_objetivo=plan.fecha_objetivo,
                estado=plan.estado,
                hitos_json=hitos_serializados,
                ahorro_verificado_kwh=plan.ahorro_verificado_kwh,
                creado_en=plan.creado_en,
                actualizado_en=plan.actualizado_en,
            )
            self._db.add(modelo)
        else:
            existente.titulo = plan.titulo
            existente.descripcion = plan.descripcion
            existente.meta_ahorro_kwh = plan.meta_ahorro_kwh
            existente.responsable = plan.responsable
            existente.fecha_inicio = plan.fecha_inicio
            existente.fecha_objetivo = plan.fecha_objetivo
            existente.estado = plan.estado
            existente.hitos_json = hitos_serializados
            existente.ahorro_verificado_kwh = plan.ahorro_verificado_kwh
            existente.actualizado_en = plan.actualizado_en
            modelo = existente
        self._db.commit()
        self._db.refresh(modelo)
        return self._to_entity(modelo)

    def obtener_por_id(self, plan_id: str) -> PlanAccionEnergetico | None:
        modelo = self._db.query(PlanAccionEnergeticoModel).filter(PlanAccionEnergeticoModel.id == plan_id).first()
        return self._to_entity(modelo) if modelo is not None else None

    def listar_por_planta(self, planta_id: str, estado: str | None = None) -> list[PlanAccionEnergetico]:
        query = self._db.query(PlanAccionEnergeticoModel).filter(PlanAccionEnergeticoModel.planta_id == planta_id)
        if estado is not None:
            query = query.filter(PlanAccionEnergeticoModel.estado == estado)
        filas = query.order_by(PlanAccionEnergeticoModel.creado_en.desc()).all()
        return [self._to_entity(f) for f in filas]
