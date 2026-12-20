"""src/infrastructure/sqlalchemy/repositories/sgc_puestas_repository.py — Repositorio SQLAlchemy SGC (#337)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.domain.sgc.calibracion_ti import (
    ChecklistVerificacionSgc,
    ItemChecklistSgc,
    ParametrosCalibracionTI,
)
from src.domain.sgc.entities import OrdenCambioSgc, PuestaEnServicio, TransicionEstadoSgc
from src.domain.sgc.ports import RepositorioOrdenesCambioSgcPort, RepositorioPuestasEnServicioPort
from src.domain.sgc.value_objects import (
    EstadoPuestaEnServicio,
    NoConformidadMetrologica,
    OrdenTrabajoSgc,
    SeveridadNoConformidad,
)
from src.infrastructure.sqlalchemy.models_sgc import OrdenCambioSgcModel, PuestaEnServicioModel


def _asegurar_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _serializar_datos(puesta: PuestaEnServicio) -> dict[str, Any]:
    return {
        "calibracion_ti": puesta.calibracion_ti.a_dict_trazabilidad() if puesta.calibracion_ti else None,
        "calibraciones_anteriores": [c.a_dict_trazabilidad() for c in puesta.calibraciones_anteriores],
        "checklist": (
            [
                {
                    "codigo": i.codigo,
                    "descripcion": i.descripcion,
                    "obligatorio": i.obligatorio,
                    "verificado": i.verificado,
                    "observacion": i.observacion,
                }
                for i in puesta.checklist.items
            ]
            if puesta.checklist
            else None
        ),
        "no_conformidades": [
            {
                "codigo": nc.codigo,
                "descripcion": nc.descripcion,
                "sugerencia_correctiva": nc.sugerencia_correctiva,
                "severidad": nc.severidad.value,
                "fase_afectada": nc.fase_afectada,
                "resuelta": nc.resuelta,
                "observacion_resolucion": nc.observacion_resolucion,
            }
            for nc in puesta.no_conformidades
        ],
        "historial": [
            {
                "estado_origen": t.estado_origen.value,
                "estado_destino": t.estado_destino.value,
                "registrado_en": _asegurar_utc(t.registrado_en).isoformat(),
                "actor": t.actor,
                "motivo": t.motivo,
            }
            for t in puesta.historial
        ],
    }


def _deserializar_calibracion(cal_raw: Any) -> ParametrosCalibracionTI | None:
    if not isinstance(cal_raw, dict):
        return None
    return ParametrosCalibracionTI(
        ct_ratio=float(cal_raw["ct_ratio"]),
        operador_responsable=str(cal_raw["operador_responsable"]),
        ct_fases_invertidas=tuple(cal_raw.get("ct_fases_invertidas") or ()),
        offsets_angulares_grados=tuple(
            (str(k), float(v)) for k, v in (cal_raw.get("offsets_angulares_grados") or {}).items()
        ),
        orden_fases=str(cal_raw.get("orden_fases") or "RST"),
        numeros_serie_sensores=tuple(
            (str(k), str(v)) for k, v in (cal_raw.get("numeros_serie_sensores") or {}).items()
        ),
        fotos_placa_refs=tuple(cal_raw.get("fotos_placa_refs") or ()),
    )


def _deserializar_checklist(chk_raw: Any) -> ChecklistVerificacionSgc | None:
    if not isinstance(chk_raw, list):
        return None
    return ChecklistVerificacionSgc(
        items=tuple(
            ItemChecklistSgc(
                codigo=str(i["codigo"]),
                descripcion=str(i["descripcion"]),
                obligatorio=bool(i.get("obligatorio", True)),
                verificado=bool(i.get("verificado", False)),
                observacion=i.get("observacion"),
            )
            for i in chk_raw
        )
    )


def _a_entidad(row: PuestaEnServicioModel) -> tuple[PuestaEnServicio, str | None]:
    datos = row.datos_json or {}
    cal = _deserializar_calibracion(datos.get("calibracion_ti"))
    calibraciones_anteriores = tuple(
        c
        for item in (datos.get("calibraciones_anteriores") or [])
        if (c := _deserializar_calibracion(item)) is not None
    )
    checklist = _deserializar_checklist(datos.get("checklist"))

    ncs = tuple(
        NoConformidadMetrologica(
            codigo=str(nc["codigo"]),
            descripcion=str(nc["descripcion"]),
            sugerencia_correctiva=str(nc["sugerencia_correctiva"]),
            severidad=SeveridadNoConformidad(str(nc["severidad"])),
            fase_afectada=nc.get("fase_afectada"),
            resuelta=bool(nc.get("resuelta", False)),
            observacion_resolucion=nc.get("observacion_resolucion"),
        )
        for nc in (datos.get("no_conformidades") or [])
    )

    historial = tuple(
        TransicionEstadoSgc(
            estado_origen=EstadoPuestaEnServicio(str(t["estado_origen"])),
            estado_destino=EstadoPuestaEnServicio(str(t["estado_destino"])),
            registrado_en=datetime.fromisoformat(str(t["registrado_en"])),
            actor=str(t["actor"]),
            motivo=t.get("motivo"),
        )
        for t in (datos.get("historial") or [])
    )

    entidad = PuestaEnServicio(
        puesta_id=row.id,
        orden_trabajo=OrdenTrabajoSgc(
            orden_trabajo_id=row.orden_trabajo_id,
            planta_id=row.planta_id,
            dispositivo_id=row.dispositivo_id,
            responsable=row.responsable,
            fecha_programada=_asegurar_utc(row.fecha_programada),
        ),
        estado=EstadoPuestaEnServicio(row.estado),
        no_conformidades=ncs,
        historial=historial,
        calibracion_ti=cal,
        calibraciones_anteriores=calibraciones_anteriores,
        checklist=checklist,
        creada_en=_asegurar_utc(row.creada_en),
        actualizada_en=_asegurar_utc(row.actualizada_en),
    )
    return entidad, row.sha256_acta


class MySQLPuestasEnServicioRepository(RepositorioPuestasEnServicioPort):
    """Repositorio SQLAlchemy compatible con MySQL 8 y SQLite."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def guardar(self, puesta: PuestaEnServicio, *, sha256_acta: str | None = None) -> PuestaEnServicio:
        existente = self.db.get(PuestaEnServicioModel, puesta.puesta_id)
        datos = _serializar_datos(puesta)
        if existente is None:
            modelo = PuestaEnServicioModel(
                id=puesta.puesta_id,
                orden_trabajo_id=puesta.orden_trabajo.orden_trabajo_id,
                planta_id=puesta.orden_trabajo.planta_id,
                dispositivo_id=puesta.orden_trabajo.dispositivo_id,
                responsable=puesta.orden_trabajo.responsable,
                fecha_programada=puesta.orden_trabajo.fecha_programada,
                estado=puesta.estado.value,
                datos_json=datos,
                sha256_acta=sha256_acta,
                creada_en=puesta.creada_en,
                actualizada_en=puesta.actualizada_en,
            )
            self.db.add(modelo)
        else:
            existente.estado = puesta.estado.value
            existente.datos_json = datos
            if sha256_acta is not None:
                existente.sha256_acta = sha256_acta
            existente.actualizada_en = puesta.actualizada_en
        self.db.commit()
        return puesta

    def obtener(self, puesta_id: str) -> tuple[PuestaEnServicio, str | None] | None:
        row = self.db.get(PuestaEnServicioModel, puesta_id)
        return _a_entidad(row) if row is not None else None

    def listar_por_planta(self, planta_id: str) -> list[tuple[PuestaEnServicio, str | None]]:
        stmt = (
            select(PuestaEnServicioModel)
            .where(PuestaEnServicioModel.planta_id == planta_id)
            .order_by(PuestaEnServicioModel.creada_en.desc())
        )
        rows = self.db.execute(stmt).scalars().all()
        return [_a_entidad(r) for r in rows]


class MySQLOrdenesCambioSgcRepository(RepositorioOrdenesCambioSgcPort):
    """Implementación SQLAlchemy para órdenes de cambio SGC."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def guardar(self, orden: OrdenCambioSgc) -> OrdenCambioSgc:
        modelo = OrdenCambioSgcModel(
            id=orden.id,
            planta_id=orden.planta_id,
            dispositivo_id=orden.dispositivo_id,
            motivo=orden.motivo,
            autorizado_por=orden.autorizado_por,
            creada_en=_asegurar_utc(orden.creada_en),
        )
        self.db.add(modelo)
        self.db.commit()
        return orden

    def obtener(self, orden_id: str) -> OrdenCambioSgc | None:
        row = self.db.get(OrdenCambioSgcModel, orden_id)
        if row is None:
            return None
        return OrdenCambioSgc(
            id=row.id,
            planta_id=row.planta_id,
            dispositivo_id=row.dispositivo_id,
            motivo=row.motivo,
            autorizado_por=row.autorizado_por,
            creada_en=_asegurar_utc(row.creada_en),
        )
