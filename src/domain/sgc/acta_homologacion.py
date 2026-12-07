"""src/domain/sgc/acta_homologacion.py — Generación determinística de acta SGC y SHA-256 (#336)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from src.domain.sgc.entities import PuestaEnServicio
from src.domain.sgc.exceptions import HomologacionBloqueadaError
from src.domain.sgc.value_objects import EstadoPuestaEnServicio


@dataclass(frozen=True)
class ActaHomologacionCertificada:
    """Evidencia documental inmutable (JSON canónico + firma SHA-256) según ISO 9001."""

    puesta_id: str
    orden_trabajo_id: str
    planta_id: str
    dispositivo_id: str
    estado: EstadoPuestaEnServicio
    responsable: str
    emitida_en: datetime
    payload_canonico: dict[str, Any]
    json_canonico: str
    sha256_acta: str


class GeneradorActaHomologacionService:
    """Servicio de dominio puro para emitir y verificar actas de homologación SGC."""

    @staticmethod
    def generar_acta(
        puesta: PuestaEnServicio,
        *,
        emitida_en: datetime | None = None,
        exigir_homologada: bool = True,
    ) -> ActaHomologacionCertificada:
        """Genera un acta determinística con JSON canónico y hash SHA-256."""
        if exigir_homologada and puesta.estado != EstadoPuestaEnServicio.HOMOLOGADA:
            raise HomologacionBloqueadaError(
                f"No se puede emitir acta certificada en estado '{puesta.estado.value}'; debe estar HOMOLOGADA."
            )

        marca_emision = emitida_en or puesta.actualizada_en or datetime.now(timezone.utc)
        payload = _construir_payload_canonico(puesta, marca_emision)
        json_canonico = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        sha256_acta = hashlib.sha256(json_canonico.encode("utf-8")).hexdigest()

        return ActaHomologacionCertificada(
            puesta_id=puesta.puesta_id,
            orden_trabajo_id=puesta.orden_trabajo.orden_trabajo_id,
            planta_id=puesta.orden_trabajo.planta_id,
            dispositivo_id=puesta.orden_trabajo.dispositivo_id,
            estado=puesta.estado,
            responsable=puesta.orden_trabajo.responsable,
            emitida_en=marca_emision,
            payload_canonico=payload,
            json_canonico=json_canonico,
            sha256_acta=sha256_acta,
        )

    @staticmethod
    def verificar_integridad(acta: ActaHomologacionCertificada) -> bool:
        """Verifica que el SHA-256 del acta coincida exactamente con su JSON canónico."""
        calculado = hashlib.sha256(acta.json_canonico.encode("utf-8")).hexdigest()
        return calculado == acta.sha256_acta


def _construir_payload_canonico(puesta: PuestaEnServicio, emitida_en: datetime) -> dict[str, Any]:
    return {
        "norma": "ISO 9001:2015",
        "puesta_id": puesta.puesta_id,
        "estado": puesta.estado.value,
        "emitida_en": emitida_en.astimezone(timezone.utc).isoformat(),
        "orden_trabajo": {
            "orden_trabajo_id": puesta.orden_trabajo.orden_trabajo_id,
            "planta_id": puesta.orden_trabajo.planta_id,
            "dispositivo_id": puesta.orden_trabajo.dispositivo_id,
            "responsable": puesta.orden_trabajo.responsable,
            "fecha_programada": puesta.orden_trabajo.fecha_programada.astimezone(timezone.utc).isoformat(),
        },
        "calibracion_ti": puesta.calibracion_ti.a_dict_trazabilidad() if puesta.calibracion_ti else None,
        "checklist": (
            [
                {
                    "codigo": item.codigo,
                    "descripcion": item.descripcion,
                    "obligatorio": item.obligatorio,
                    "verificado": item.verificado,
                    "observacion": item.observacion,
                }
                for item in puesta.checklist.items
            ]
            if puesta.checklist
            else []
        ),
        "no_conformidades": [
            {
                "codigo": nc.codigo,
                "descripcion": nc.descripcion,
                "severidad": nc.severidad.value,
                "fase_afectada": nc.fase_afectada,
                "resuelta": nc.resuelta,
                "observacion_resolucion": nc.observacion_resolucion,
                "sugerencia_correctiva": nc.sugerencia_correctiva,
            }
            for nc in puesta.no_conformidades
        ],
        "historial": [
            {
                "estado_origen": t.estado_origen.value,
                "estado_destino": t.estado_destino.value,
                "registrado_en": t.registrado_en.astimezone(timezone.utc).isoformat(),
                "actor": t.actor,
                "motivo": t.motivo,
            }
            for t in puesta.historial
        ],
    }
