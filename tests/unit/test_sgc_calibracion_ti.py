"""tests/unit/test_sgc_calibracion_ti.py — Tests unitarios para SGC-2 (#334)."""

from datetime import datetime, timezone

import pytest

from src.domain.sgc.calibracion_ti import (
    ChecklistVerificacionSgc,
    ParametrosCalibracionTI,
    TrazabilidadCalibracionTIService,
)
from src.domain.sgc.entities import PuestaEnServicio
from src.domain.sgc.exceptions import (
    CalibracionTIInvalidaError,
    HomologacionBloqueadaError,
    TransicionSgcInvalidaError,
)
from src.domain.sgc.value_objects import EstadoPuestaEnServicio, OrdenTrabajoSgc


def _puesta_en_validacion() -> PuestaEnServicio:
    orden = OrdenTrabajoSgc(
        orden_trabajo_id="OT-2026-010",
        planta_id="planta-1",
        dispositivo_id="dev-ti-01",
        responsable="instalador@datamaq.com.ar",
        fecha_programada=datetime(2026, 12, 6, 14, 0, tzinfo=timezone.utc),
    )
    p = PuestaEnServicio(puesta_id="PES-TI-001", orden_trabajo=orden)
    p = p.avanzar_a(EstadoPuestaEnServicio.RELEVAMIENTO_IN_SITU, "instalador@datamaq.com.ar")
    p = p.avanzar_a(EstadoPuestaEnServicio.CONEXIONADO_FISICO, "instalador@datamaq.com.ar")
    return p.avanzar_a(EstadoPuestaEnServicio.VALIDACION_METROLOGICA, "instalador@datamaq.com.ar")


def _calibracion_valida() -> ParametrosCalibracionTI:
    return ParametrosCalibracionTI(
        ct_ratio=200.0,
        operador_responsable="instalador@datamaq.com.ar",
        ct_fases_invertidas=(),
        offsets_angulares_grados=(("R", 0.0), ("S", 0.0), ("T", 0.0)),
        orden_fases="RST",
        numeros_serie_sensores=(("R", "SN-R-100"), ("S", "SN-S-101"), ("T", "SN-T-102")),
        fotos_placa_refs=("s3://evidencia/placa_ti_01.jpg",),
    )


class TestParametrosCalibracionTI:
    def test_creacion_y_serializacion_trazabilidad(self) -> None:
        cal = _calibracion_valida()
        snap = cal.a_dict_trazabilidad()
        assert snap["ct_ratio"] == 200.0
        assert snap["orden_fases"] == "RST"
        assert snap["numeros_serie_sensores"] == {"R": "SN-R-100", "S": "SN-S-101", "T": "SN-T-102"}
        assert snap["fotos_placa_refs"] == ["s3://evidencia/placa_ti_01.jpg"]

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"ct_ratio": 0, "operador_responsable": "op@datamaq.com.ar"},
            {"ct_ratio": 100, "operador_responsable": " "},
            {"ct_ratio": 100, "operador_responsable": "op", "orden_fases": "RRST"},
            {"ct_ratio": 100, "operador_responsable": "op", "ct_fases_invertidas": ("X",)},
            {"ct_ratio": 100, "operador_responsable": "op", "offsets_angulares_grados": (("R", 200.0),)},
            {"ct_ratio": 100, "operador_responsable": "op", "numeros_serie_sensores": (("R", " "),)},
        ],
    )
    def test_validaciones_invariantes_calibracion(self, kwargs: dict) -> None:
        with pytest.raises(CalibracionTIInvalidaError):
            ParametrosCalibracionTI(**kwargs)


class TestChecklistYIntegracionAuditoriaTI:
    def test_checklist_incompleto_bloquea_homologacion(self) -> None:
        checklist = ChecklistVerificacionSgc.checklist_base_ti()
        p = _puesta_en_validacion().actualizar_checklist(checklist)
        assert checklist.esta_completo_obligatorios is False

        with pytest.raises(HomologacionBloqueadaError):
            p.avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, "supervisor@datamaq.com.ar")

        for item in checklist.items:
            checklist = checklist.marcar_item(item.codigo, verificado=True, observacion="OK en campo")
        p_ok = p.actualizar_checklist(checklist)
        homologada = p_ok.avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, "supervisor@datamaq.com.ar")
        assert homologada.estado == EstadoPuestaEnServicio.HOMOLOGADA

    def test_registro_calibracion_genera_evento_auditoria_y_protege_homologada(self) -> None:
        p = _puesta_en_validacion()
        cal1 = _calibracion_valida()
        p, reg1 = p.registrar_calibracion_ti(cal1, actor="instalador@datamaq.com.ar")

        assert reg1.device_id == "dev-ti-01"
        assert reg1.tipo_cambio == "CALIBRACION_TI_SGC"
        assert reg1.valor_anterior is None
        assert reg1.valor_nuevo["ct_ratio"] == 200.0

        homologada = p.avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, "supervisor@datamaq.com.ar")
        cal2 = ParametrosCalibracionTI(ct_ratio=400.0, operador_responsable="sup@datamaq.com.ar")

        with pytest.raises(TransicionSgcInvalidaError):
            homologada.registrar_calibracion_ti(cal2, actor="sup@datamaq.com.ar")

        actualizada, reg2 = homologada.registrar_calibracion_ti(
            cal2,
            actor="sup@datamaq.com.ar",
            motivo="Reemplazo de TI por ampliación",
            orden_cambio_id="OC-2026-09",
        )
        assert actualizada.calibracion_ti is not None
        assert actualizada.calibracion_ti.ct_ratio == 400.0
        assert reg2.valor_anterior is not None
        assert reg2.valor_anterior["ct_ratio"] == 200.0
        assert "[OC-2026-09]" in reg2.motivo

    def test_trazabilidad_service_exige_campos_obligatorios(self) -> None:
        with pytest.raises(CalibracionTIInvalidaError):
            TrazabilidadCalibracionTIService.generar_registro_auditoria(
                device_id="",
                calibracion_nueva=_calibracion_valida(),
                usuario="op",
                motivo="alta",
            )
