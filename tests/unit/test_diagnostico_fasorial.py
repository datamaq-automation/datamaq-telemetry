"""tests/unit/test_diagnostico_fasorial.py."""

from datetime import datetime, timezone

import pytest

from src.application.dtos.telemetria_dto import DiagnosticoFaseDTO, DiagnosticoFasesDispositivoDTO
from src.application.mappers.telemetria_mapper import TelemetriaMapper
from src.domain.telemetria.entities import LecturaInstantanea, MedicionFase
from src.domain.telemetria.servicios.analizador_fasorial import AnalizadorFasorialService
from src.domain.telemetria.value_objects import Corriente, PotenciaActiva, PotenciaReactiva, Tension


def test_analizador_fasorial_fase_balanceada():
    fase = MedicionFase(
        tension=Tension(220.0),
        corriente=Corriente(10.0),
        potencia_activa=PotenciaActiva(2134.0),
        potencia_reactiva=PotenciaReactiva(536.0),
    )
    eval_fase = AnalizadorFasorialService.evaluar_fase(fase)
    assert eval_fase.fp_original is not None
    assert eval_fase.fp_original >= 0.95
    assert eval_fase.rotacion_optima_sugerida == "0°"


def test_analizador_fasorial_detecta_desfasaje_fase_t():
    fase_t_anomala = MedicionFase(
        tension=Tension(221.0),
        corriente=Corriente(120.0),
        potencia_activa=PotenciaActiva(6432.0),
        potencia_reactiva=PotenciaReactiva(-27539.0),
    )
    eval_fase = AnalizadorFasorialService.evaluar_fase(fase_t_anomala)
    assert eval_fase.fp_original is not None
    assert eval_fase.fp_original < 0.30
    assert eval_fase.rotacion_optima_sugerida in ("+60°", "-120°")
    assert eval_fase.fp_con_rotacion_optima is not None
    assert eval_fase.fp_con_rotacion_optima >= 0.90


def test_analizador_fasorial_diagnostico_general():
    lectura = LecturaInstantanea(
        id=1,
        dispositivo_id="dev-test",
        registrado_en=datetime.now(timezone.utc),
        fase_r=MedicionFase(
            potencia_activa=PotenciaActiva(20000.0),
            potencia_reactiva=PotenciaReactiva(5000.0),
        ),
        fase_s=MedicionFase(
            potencia_activa=PotenciaActiva(16000.0),
            potencia_reactiva=PotenciaReactiva(16000.0),
        ),
        fase_t=MedicionFase(
            potencia_activa=PotenciaActiva(6000.0),
            potencia_reactiva=PotenciaReactiva(-27000.0),
        ),
    )
    diag = AnalizadorFasorialService.diagnosticar_lectura("dev-test", lectura)
    assert "desfasaje" in diag.diagnostico_general.lower() or "cruce" in diag.diagnostico_general.lower()
    assert "bornes" in diag.recomendacion_hardware.lower() or "v_s" in diag.recomendacion_hardware.lower()


def test_analizador_fasorial_detecta_desfasaje_fase_r():
    """Incidente #87: Detectar anomalía de desfasaje cruzado o polaridad en Fase R."""
    lectura = LecturaInstantanea(
        id=2,
        dispositivo_id="trafo-2",
        registrado_en=datetime.now(timezone.utc),
        fase_r=MedicionFase(
            potencia_activa=PotenciaActiva(5000.0),
            potencia_reactiva=PotenciaReactiva(-25000.0),
        ),
        fase_s=MedicionFase(
            potencia_activa=PotenciaActiva(20000.0),
            potencia_reactiva=PotenciaReactiva(5000.0),
        ),
        fase_t=MedicionFase(
            potencia_activa=PotenciaActiva(20000.0),
            potencia_reactiva=PotenciaReactiva(5000.0),
        ),
    )
    diag = AnalizadorFasorialService.diagnosticar_lectura("trafo-2", lectura)
    assert any("Fase R con desfasaje cruzado" in a for a in diag.alertas_fasoriales)
    assert not diag.rotacion_correcta


def test_analizador_fasorial_ignora_fases_sin_ti_en_bifasico():
    """Trafo 1 y 2: Cuando fases_con_ti es ('R', 'S'), no emitir alertas de desfasaje sobre fase T sin TI."""
    lectura = LecturaInstantanea(
        id=3,
        dispositivo_id="trafo-2-bifasico",
        registrado_en=datetime.now(timezone.utc),
        fase_r=MedicionFase(
            potencia_activa=PotenciaActiva(20000.0),
            potencia_reactiva=PotenciaReactiva(5000.0),
        ),
        fase_s=MedicionFase(
            potencia_activa=PotenciaActiva(20000.0),
            potencia_reactiva=PotenciaReactiva(5000.0),
        ),
        fase_t=MedicionFase(
            potencia_activa=PotenciaActiva(2000.0),
            potencia_reactiva=PotenciaReactiva(-20000.0),  # T desfasada pero sin TI
        ),
    )
    # Sin monitoreo en T
    diag = AnalizadorFasorialService.diagnosticar_lectura("trafo-2-bifasico", lectura, fases_con_ti=["R", "S"])
    assert not any("Fase T" in a for a in diag.alertas_fasoriales)
    assert diag.rotacion_correcta


def test_analizador_fasorial_detecta_banco_capacitores_en_vacio():
    """Incidente #87: Carga capacitiva pura fuera de turno (banco de capacitores sin carga activa)."""
    lectura = LecturaInstantanea(
        id=4,
        dispositivo_id="trafo-banco",
        registrado_en=datetime.now(timezone.utc),
        fase_r=MedicionFase(
            potencia_activa=PotenciaActiva(-150.0),  # P ≈ 0
            potencia_reactiva=PotenciaReactiva(-40000.0),  # -40 kvar banco
        ),
        fase_s=MedicionFase(
            potencia_activa=PotenciaActiva(0.0),
            potencia_reactiva=PotenciaReactiva(-40000.0),
        ),
        fase_t=MedicionFase(
            potencia_activa=PotenciaActiva(0.0),
            potencia_reactiva=PotenciaReactiva(0.0),
        ),
    )
    diag = AnalizadorFasorialService.diagnosticar_lectura("trafo-banco", lectura, fases_con_ti=["R", "S"])
    assert any("Carga puramente capacitiva" in a for a in diag.alertas_fasoriales)


def test_la_secuencia_de_fases_no_se_afirma_sin_haberla_medido():
    """#526: los medidores solo envían módulos y potencias por fase; no hay ángulos entre tensiones."""
    lectura = LecturaInstantanea(
        id=None,
        dispositivo_id="dev-test",
        registrado_en=datetime.now(timezone.utc),
        fase_r=MedicionFase(),
        fase_s=MedicionFase(),
        fase_t=MedicionFase(),
    )

    diag = AnalizadorFasorialService.diagnosticar_lectura("dev-test", lectura)

    assert diag.secuencia_fases == "NO_DETERMINADA"
    assert TelemetriaMapper.diagnostico_fasorial_to_dto(diag).secuencia_fases == "NO_DETERMINADA"
    assert DiagnosticoFasesDispositivoDTO.model_fields["secuencia_fases"].default == "NO_DETERMINADA"


_OK = MedicionFase(Tension(220.0), Corriente(10.0), PotenciaActiva(2100.0), PotenciaReactiva(500.0))
_SIN_DATOS = MedicionFase()
_SIN_TI = MedicionFase(Tension(220.0), Corriente(0.0), PotenciaActiva(0.0), PotenciaReactiva(0.0))
_CRUZADA = MedicionFase(Tension(220.0), Corriente(100.0), PotenciaActiva(5000.0), PotenciaReactiva(-25000.0))


@pytest.mark.parametrize(
    ("fases", "con_ti", "rotacion"),
    [
        ((_OK, _OK, _OK), None, True),
        ((_SIN_DATOS, _SIN_DATOS, _SIN_DATOS), None, None),
        ((_SIN_DATOS, _OK, _OK), None, None),
        ((_SIN_TI, _OK, _OK), None, None),
        ((_OK, _OK, _SIN_DATOS), ["R", "S"], True),  # T sin TI: no se evalúa
        ((_CRUZADA, _OK, _OK), None, False),
        ((_OK, _CRUZADA, _SIN_DATOS), None, False),  # una anomalía detectada manda sobre lo que falta
    ],
)
def test_rotacion_correcta_solo_afirma_lo_que_se_puede_evaluar(fases, con_ti, rotacion):
    lectura = LecturaInstantanea(None, "d", datetime.now(timezone.utc), *fases)

    diag = AnalizadorFasorialService.diagnosticar_lectura("d", lectura, fases_con_ti=con_ti)
    dto = TelemetriaMapper.diagnostico_fasorial_to_dto(diag)

    assert diag.rotacion_correcta is rotacion
    assert dto.rotacion_correcta is rotacion
    assert ("Sin indicios de TI mal asociado" in diag.diagnostico_general) is (rotacion is True)
    texto = diag.diagnostico_general + diag.recomendacion_hardware
    assert not any(p in texto for p in ("equilibrados", "normal", "coherentes", "No se requiere intervención"))
    if rotacion is True:
        assert "secuencia de fases no se verifica" in diag.diagnostico_general
    if any(f in (_SIN_DATOS, _SIN_TI) for f in fases[:2]):
        assert "Faltan datos" in diag.diagnostico_general


@pytest.mark.parametrize(
    ("fase", "estado"),
    [
        (_SIN_DATOS, "SIN_DATOS"),
        (MedicionFase(Tension(220.0)), "SIN_DATOS"),
        (MedicionFase(Tension(220.0), Corriente(8.0)), "SIN_DATOS"),  # sin P/Q no hay nada que evaluar
        (MedicionFase(Tension(220.0), Corriente(0.0)), "DESCONECTADO"),
        (_SIN_TI, "DESCONECTADO"),
    ],
)
def test_una_fase_sin_lecturas_no_figura_como_desconectada(fase, estado):
    lectura = LecturaInstantanea(None, "d", datetime.now(timezone.utc), fase, _OK, _OK)

    dto = TelemetriaMapper.diagnostico_fasorial_to_dto(AnalizadorFasorialService.diagnosticar_lectura("d", lectura))

    assert dto.fase_r.estado_ti == estado
    assert dto.fase_r.validez_metrologica is False


def test_openapi_documenta_rotacion_correcta_y_estado_ti():
    rotacion = DiagnosticoFasesDispositivoDTO.model_fields["rotacion_correcta"].description or ""
    estado = DiagnosticoFaseDTO.model_fields["estado_ti"].description or ""

    assert all(v in rotacion for v in ("true", "false", "null"))
    assert "SIN_DATOS" in estado
