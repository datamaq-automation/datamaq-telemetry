"""tests/unit/test_sgc_acta_homologacion.py — Tests unitarios para SGC-4 (#336)."""

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from src.domain.sgc.acta_homologacion import GeneradorActaHomologacionService
from src.domain.sgc.calibracion_ti import ChecklistVerificacionSgc, ParametrosCalibracionTI
from src.domain.sgc.entities import PuestaEnServicio
from src.domain.sgc.exceptions import HomologacionBloqueadaError
from src.domain.sgc.value_objects import EstadoPuestaEnServicio, OrdenTrabajoSgc
from src.infrastructure.pdf.generador_acta_sgc import generar_pdf_acta_homologacion


def _puesta_homologada() -> PuestaEnServicio:
    ts = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)
    orden = OrdenTrabajoSgc(
        orden_trabajo_id="OT-2026-099",
        planta_id="planta-1",
        dispositivo_id="dev-sgc-99",
        responsable="tecnico@datamaq.com.ar",
        fecha_programada=ts,
    )
    cal = ParametrosCalibracionTI(
        ct_ratio=300.0,
        operador_responsable="tecnico@datamaq.com.ar",
        numeros_serie_sensores=(("R", "SN-1"), ("S", "SN-2"), ("T", "SN-3")),
    )
    checklist = ChecklistVerificacionSgc.checklist_base_ti()
    for item in checklist.items:
        checklist = checklist.marcar_item(item.codigo, verificado=True, observacion="OK")

    p = PuestaEnServicio(puesta_id="PES-ACTA-01", orden_trabajo=orden, creada_en=ts, actualizada_en=ts)
    p = p.avanzar_a(EstadoPuestaEnServicio.RELEVAMIENTO_IN_SITU, "tecnico@datamaq.com.ar", en=ts)
    p = p.avanzar_a(EstadoPuestaEnServicio.CONEXIONADO_FISICO, "tecnico@datamaq.com.ar", en=ts)
    p, _ = p.registrar_calibracion_ti(cal, actor="tecnico@datamaq.com.ar", en=ts)
    p = p.actualizar_checklist(checklist)
    p = p.avanzar_a(EstadoPuestaEnServicio.VALIDACION_METROLOGICA, "tecnico@datamaq.com.ar", en=ts)
    return p.avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, "supervisor@datamaq.com.ar", en=ts)


class TestActaHomologacionCertificada:
    def test_bloquea_emision_si_no_esta_homologada(self) -> None:
        orden = OrdenTrabajoSgc(
            orden_trabajo_id="OT-1",
            planta_id="planta-1",
            dispositivo_id="dev-1",
            responsable="op@datamaq.com.ar",
            fecha_programada=datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc),
        )
        puesta = PuestaEnServicio(puesta_id="PES-PEND", orden_trabajo=orden)
        with pytest.raises(HomologacionBloqueadaError):
            GeneradorActaHomologacionService.generar_acta(puesta)

    def test_generacion_deterministica_json_sha256_y_pdf(self) -> None:
        puesta = _puesta_homologada()
        emision = datetime(2026, 12, 6, 18, 0, tzinfo=timezone.utc)

        acta1 = GeneradorActaHomologacionService.generar_acta(puesta, emitida_en=emision)
        acta2 = GeneradorActaHomologacionService.generar_acta(puesta, emitida_en=emision)

        assert acta1.json_canonico == acta2.json_canonico
        assert acta1.sha256_acta == acta2.sha256_acta
        assert len(acta1.sha256_acta) == 64
        assert GeneradorActaHomologacionService.verificar_integridad(acta1) is True

        pdf1 = generar_pdf_acta_homologacion(acta1)
        pdf2 = generar_pdf_acta_homologacion(acta2)
        assert pdf1 == pdf2
        assert pdf1.startswith(b"%PDF-1.4")
        assert b"%%EOF" in pdf1
        assert acta1.sha256_acta.encode("ascii") in pdf1
        assert b"PES-ACTA-01" in pdf1

    def test_detecta_adulteracion_de_json_canonico(self) -> None:
        acta = GeneradorActaHomologacionService.generar_acta(_puesta_homologada())
        adulterada = replace(acta, json_canonico=acta.json_canonico.replace("300.0", "999.0"))
        assert GeneradorActaHomologacionService.verificar_integridad(adulterada) is False
