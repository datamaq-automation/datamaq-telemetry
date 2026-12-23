"""tests/unit/test_asistencia_diagnostico.py — Reglas del diagnóstico de asistencia técnica (#321)."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from src.domain.asistencia.entities import EvidenciaEquipo, Hallazgo
from src.domain.asistencia.services import SUGERENCIAS, DiagnosticadorAsistencia
from src.domain.asistencia.value_objects import MotivoAsistencia, NivelHallazgo
from src.domain.telemetria.entities import AlertaDispositivo, Dispositivo, LecturaInstantanea, MedicionFase
from src.domain.telemetria.value_objects import (
    Corriente,
    EstadoDispositivo,
    FactorPotencia,
    MacAddress,
    PotenciaActiva,
    SeveridadAlerta,
    Tension,
)

AHORA = datetime(2026, 12, 23, 15, tzinfo=timezone.utc)
RECIENTE, VIEJO = AHORA - timedelta(seconds=900), AHORA - timedelta(seconds=901)
ONLINE, OFFLINE = EstadoDispositivo.ONLINE, EstadoDispositivo.OFFLINE
SIN_DATOS, DUDOSA, ALARMA = MotivoAsistencia.SIN_DATOS, MotivoAsistencia.MEDICION_DUDOSA, MotivoAsistencia.ALARMA


def _equipo(visto: datetime | None = RECIENTE, estado: EstadoDispositivo = ONLINE, activo: bool = True) -> Dispositivo:
    return Dispositivo(
        id="d-1",
        device_uid=MacAddress("AA:BB:CC:DD:EE:01"),
        nombre="Tablero 1",
        planta_id="p-1",
        estado=estado,
        visto_por_ultima_vez=visto,
        esta_activo=activo,
    )


def _lectura(en: datetime = RECIENTE) -> LecturaInstantanea:
    fase = MedicionFase(tension=Tension(221.34), corriente=Corriente(10.0))
    return LecturaInstantanea(
        id=1,
        dispositivo_id="d-1",
        registrado_en=en,
        fase_r=fase,
        fase_s=fase,
        fase_t=fase,
        potencia_activa_total=PotenciaActiva(6200.0),
        factor_potencia_total=FactorPotencia(0.93),
    )


def _alerta(severidad: SeveridadAlerta, tipo: str, en: datetime = RECIENTE, resuelta: bool = False):
    return AlertaDispositivo(
        id=1,
        dispositivo_id="d-1",
        tipo_alerta=tipo,
        severidad=severidad,
        mensaje="Mensaje técnico",
        disparada_en=VIEJO,
        ultima_deteccion_en=en,
        esta_resuelta=resuelta,
    )


def _evaluar(motivo: MotivoAsistencia, *equipos: EvidenciaEquipo) -> list[Hallazgo]:
    return list(DiagnosticadorAsistencia(900).evaluar(motivo, equipos, AHORA).hallazgos)


@pytest.mark.parametrize(
    ("equipo", "lectura", "codigo", "nivel", "medido_en"),
    [
        (_equipo(), None, "equipo_con_datos", NivelHallazgo.OK, RECIENTE),
        (_equipo(VIEJO, OFFLINE), None, "equipo_sin_senal", NivelHallazgo.PROBLEMA, VIEJO),
        # El estado guardado dice ONLINE, pero la hora lo contradice: nunca `ok`.
        (_equipo(VIEJO), None, "equipo_dato_atrasado", NivelHallazgo.ATENCION, VIEJO),
        (_equipo(), _lectura(VIEJO), "equipo_medicion_atrasada", NivelHallazgo.ATENCION, VIEJO),
        (_equipo(None), None, "equipo_sin_registros", NivelHallazgo.SIN_DATO, None),
        (_equipo(None, OFFLINE), None, "equipo_sin_registros", NivelHallazgo.SIN_DATO, None),
        (_equipo(None), _lectura(), "equipo_con_datos", NivelHallazgo.OK, RECIENTE),
        (_equipo(activo=False), None, "equipo_inactivo", NivelHallazgo.ATENCION, RECIENTE),
        (_equipo(VIEJO, OFFLINE, activo=False), None, "equipo_inactivo", NivelHallazgo.ATENCION, VIEJO),
    ],
)
def test_estado_del_equipo(equipo, lectura, codigo, nivel, medido_en) -> None:
    (hallazgo,) = _evaluar(SIN_DATOS, EvidenciaEquipo(equipo, lectura))
    assert (hallazgo.codigo, hallazgo.nivel, hallazgo.medido_en) == (codigo, nivel, medido_en)
    assert (hallazgo.dispositivo_id, hallazgo.dispositivo_nombre) == ("d-1", "Tablero 1")


def test_hora_sin_zona_se_toma_como_utc() -> None:
    (hallazgo,) = _evaluar(SIN_DATOS, EvidenciaEquipo(_equipo(VIEJO.replace(tzinfo=None))))
    assert (hallazgo.codigo, hallazgo.medido_en) == ("equipo_dato_atrasado", VIEJO)


def test_medicion_dudosa_muestra_los_valores_sin_juzgar_al_medidor() -> None:
    estado, lectura = _evaluar(DUDOSA, EvidenciaEquipo(_equipo(), _lectura()))
    assert (estado.codigo, lectura.codigo, lectura.medido_en) == ("equipo_con_datos", "lectura_reciente", RECIENTE)
    assert lectura.nivel is NivelHallazgo.INFORMATIVO
    assert lectura.texto == (
        "Última lectura: tensión R 221,3 V, S 221,3 V, T 221,3 V; corriente R 10,0 A, S 10,0 A, T 10,0 A; "
        "potencia activa 6,20 kW; factor de potencia 0,93."
    )


def test_medicion_dudosa_no_muestra_corriente_de_una_fase_sin_transformador() -> None:
    equipo = replace(_equipo(), fases_con_ti="R")
    assert "corriente R 10,0 A;" in _evaluar(DUDOSA, EvidenciaEquipo(equipo, _lectura()))[1].texto


@pytest.mark.parametrize(
    ("equipo", "lectura", "codigo", "nivel"),
    [
        (_equipo(), _lectura(VIEJO), "lectura_atrasada", NivelHallazgo.ATENCION),
        (_equipo(), None, "lectura_sin_valores", NivelHallazgo.SIN_DATO),
        (
            _equipo(),
            LecturaInstantanea(1, "d-1", RECIENTE, MedicionFase(), MedicionFase(), MedicionFase()),
            "lectura_sin_valores",
            NivelHallazgo.SIN_DATO,
        ),
        (_equipo(activo=False), _lectura(), "lectura_reciente", NivelHallazgo.ATENCION),
    ],
)
def test_medicion_dudosa_casos_limite(equipo, lectura, codigo, nivel) -> None:
    hallazgo = _evaluar(DUDOSA, EvidenciaEquipo(equipo, lectura))[1]
    assert (hallazgo.codigo, hallazgo.nivel) == (codigo, nivel)
    assert ("inactivo" in hallazgo.texto) is not equipo.esta_activo


def test_alarmas_ordenadas_por_severidad_y_con_su_ultima_deteccion() -> None:
    alertas = (
        _alerta(SeveridadAlerta.WARNING, "BAJA_TENSION"),
        _alerta(SeveridadAlerta.CRITICAL, "FALTA_FASE", VIEJO),
        _alerta(SeveridadAlerta.CRITICAL, "SOBRETENSION", resuelta=True),
    )
    critica, aviso = _evaluar(ALARMA, EvidenciaEquipo(_equipo(), None, alertas))
    assert (critica.texto, critica.nivel) == ("Alarma abierta: falta tensión.", NivelHallazgo.PROBLEMA)
    assert critica.medido_en == VIEJO
    assert (aviso.texto, aviso.nivel) == ("Alarma abierta: tensión baja.", NivelHallazgo.ATENCION)


def test_alarma_de_un_equipo_inactivo_lo_aclara() -> None:
    evidencia = EvidenciaEquipo(_equipo(activo=False), None, (_alerta(SeveridadAlerta.WARNING, "BAJA_TENSION"),))
    alarma, estado = _evaluar(ALARMA, evidencia)
    assert alarma.texto.endswith("El equipo figura como inactivo.")
    assert estado.codigo == "equipo_inactivo"


def test_sin_alarmas_avisa_si_el_equipo_no_tiene_datos_al_dia() -> None:
    assert [h.codigo for h in _evaluar(ALARMA, EvidenciaEquipo(_equipo()))] == ["sin_alarmas_abiertas"]
    codigos = [h.codigo for h in _evaluar(ALARMA, EvidenciaEquipo(_equipo(VIEJO, OFFLINE)))]
    assert codigos == ["sin_alarmas_abiertas", "equipo_sin_senal"]


@pytest.mark.parametrize("motivo", [MotivoAsistencia.USO_DE_LA_APP, MotivoAsistencia.OTRO])
def test_motivos_que_no_revisan_equipos_solo_sugieren(motivo: MotivoAsistencia) -> None:
    diagnostico = DiagnosticadorAsistencia(900).evaluar(motivo, [EvidenciaEquipo(_equipo())], AHORA)
    assert (diagnostico.hallazgos, diagnostico.sugerencia) == ((), SUGERENCIAS[motivo])


def test_planta_sin_equipos() -> None:
    assert [h.codigo for h in _evaluar(SIN_DATOS)] == ["planta_sin_equipos"]


@pytest.mark.parametrize("motivo", [SIN_DATOS, DUDOSA])
def test_la_sugerencia_advierte_que_no_abra_el_tablero(motivo: MotivoAsistencia) -> None:
    sugerencia = DiagnosticadorAsistencia(900).evaluar(motivo, [EvidenciaEquipo(_equipo())], AHORA).sugerencia
    assert "No abras el tablero" in sugerencia
    assert "solo personal electricista habilitado" in sugerencia
