"""tests/unit/test_sgc_puesta_en_servicio.py — Tests unitarios para SGC-1 (#333)."""

from datetime import datetime, timezone

import pytest

from src.domain.sgc.entities import PuestaEnServicio
from src.domain.sgc.exceptions import (
    HomologacionBloqueadaError,
    PuestaEnServicioInvalidaError,
    TransicionSgcInvalidaError,
)
from src.domain.sgc.value_objects import (
    EstadoPuestaEnServicio,
    NoConformidadMetrologica,
    OrdenTrabajoSgc,
    SeveridadNoConformidad,
)


def _orden_base() -> OrdenTrabajoSgc:
    return OrdenTrabajoSgc(
        orden_trabajo_id="OT-2026-001",
        planta_id="planta-1",
        dispositivo_id="dev-01",
        responsable="tecnico@datamaq.com.ar",
        fecha_programada=datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc),
    )


def _puesta_en_validacion() -> PuestaEnServicio:
    p = PuestaEnServicio(puesta_id="PES-001", orden_trabajo=_orden_base())
    p = p.avanzar_a(EstadoPuestaEnServicio.RELEVAMIENTO_IN_SITU, "tecnico@datamaq.com.ar")
    p = p.avanzar_a(EstadoPuestaEnServicio.CONEXIONADO_FISICO, "tecnico@datamaq.com.ar")
    return p.avanzar_a(EstadoPuestaEnServicio.VALIDACION_METROLOGICA, "tecnico@datamaq.com.ar")


class TestPuestaEnServicioMaquinaEstados:
    def test_flujo_completo_hasta_homologada(self) -> None:
        p = _puesta_en_validacion()
        homologada = p.avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, "supervisor@datamaq.com.ar")

        assert homologada.estado == EstadoPuestaEnServicio.HOMOLOGADA
        assert len(homologada.historial) == 4
        assert homologada.historial[-1].estado_origen == EstadoPuestaEnServicio.VALIDACION_METROLOGICA
        assert homologada.historial[-1].estado_destino == EstadoPuestaEnServicio.HOMOLOGADA

    def test_transicion_ilegal_lanza_error(self) -> None:
        p = PuestaEnServicio(puesta_id="PES-002", orden_trabajo=_orden_base())
        with pytest.raises(TransicionSgcInvalidaError):
            p.avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, "tecnico@datamaq.com.ar")

        with pytest.raises(TransicionSgcInvalidaError):
            p.avanzar_a(EstadoPuestaEnServicio.CONEXIONADO_FISICO, "tecnico@datamaq.com.ar")

    def test_homologada_es_estado_terminal(self) -> None:
        homologada = _puesta_en_validacion().avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, "supervisor@datamaq.com.ar")
        for destino in EstadoPuestaEnServicio:
            with pytest.raises(TransicionSgcInvalidaError):
                homologada.avanzar_a(destino, "supervisor@datamaq.com.ar")

    def test_bloquea_homologacion_con_no_conformidades_abiertas(self) -> None:
        nc = NoConformidadMetrologica(
            codigo="NC-FASE-INV",
            descripcion="Potencia activa negativa en fase R",
            sugerencia_correctiva="Invertir pinza del TI en fase R.",
            severidad=SeveridadNoConformidad.CRITICA,
            fase_afectada="R",
        )
        p = _puesta_en_validacion().registrar_no_conformidad(nc)
        assert p.tiene_no_conformidades_abiertas is True

        with pytest.raises(HomologacionBloqueadaError):
            p.avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, "supervisor@datamaq.com.ar")

        resuelta = p.resolver_no_conformidad("NC-FASE-INV", "Pinza corregida e inspeccionada.")
        assert resuelta.tiene_no_conformidades_abiertas is False
        homologada = resuelta.avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, "supervisor@datamaq.com.ar")
        assert homologada.estado == EstadoPuestaEnServicio.HOMOLOGADA

    def test_rechazo_y_reapertura_a_conexionado_fisico(self) -> None:
        p = _puesta_en_validacion()
        rechazada = p.avanzar_a(
            EstadoPuestaEnServicio.RECHAZADA_NO_CONFORME,
            "supervisor@datamaq.com.ar",
            motivo="TI mal polarizado",
        )
        assert rechazada.estado == EstadoPuestaEnServicio.RECHAZADA_NO_CONFORME

        reabierta = rechazada.avanzar_a(EstadoPuestaEnServicio.CONEXIONADO_FISICO, "tecnico@datamaq.com.ar")
        assert reabierta.estado == EstadoPuestaEnServicio.CONEXIONADO_FISICO

    def test_validaciones_basicas_de_invariantes(self) -> None:
        with pytest.raises(PuestaEnServicioInvalidaError):
            PuestaEnServicio(puesta_id=" ", orden_trabajo=_orden_base())

        with pytest.raises(HomologacionBloqueadaError):
            PuestaEnServicio(
                puesta_id="PES-BAD",
                orden_trabajo=_orden_base(),
                estado=EstadoPuestaEnServicio.HOMOLOGADA,
                no_conformidades=(
                    NoConformidadMetrologica(
                        codigo="NC-1",
                        descripcion="Falla",
                        sugerencia_correctiva="Revisar",
                    ),
                ),
            )
