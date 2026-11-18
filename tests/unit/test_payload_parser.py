"""tests/unit/test_payload_parser.py — Pruebas de parseo de payloads de telemetría y fases con TI."""

from datetime import datetime, timezone

from src.application.mappers.payload_telemetria_parser import TelemetriaPayloadParser
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import MacAddress


def _crear_dispositivo(**kwargs) -> Dispositivo:
    defaults = {
        "id": "dev-01",
        "device_uid": MacAddress("AABBCCDDEEFF"),
        "nombre": "Medidor Prueba",
        "tipo_instalacion": "CONSUMO",
    }
    defaults.update(kwargs)
    return Dispositivo(**defaults)


def test_payload_plano_dispositivo_fases_ti_r_no_triplica_s_tot():
    """Valida que un dispositivo con fases_con_ti='R' ante payload plano conserve s_tot=510 VA y no 1530 VA."""
    disp = _crear_dispositivo(fases_con_ti="R")
    payload = {"p": 500.0, "q": 100.0, "s": 510.0}
    now = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)

    lectura = TelemetriaPayloadParser.parsear_instantanea(payload, disp, now)

    assert lectura.potencia_aparente_total is not None
    assert lectura.potencia_aparente_total.va == 510.0
    assert lectura.potencia_activa_total is not None
    assert lectura.potencia_activa_total.vatios == 500.0
    assert lectura.potencia_reactiva_total is not None
    assert lectura.potencia_reactiva_total.var == 100.0

    # Fases virtuales S y T no deben tener potencia aparente ni activa
    assert lectura.fase_r.potencia_aparente is not None
    assert lectura.fase_r.potencia_aparente.va == 510.0
    assert lectura.fase_s.potencia_aparente is None
    assert lectura.fase_t.potencia_aparente is None


def test_payload_plano_monofasico_no_multiplica_potencia():
    """Dispositivo monofásico 1P2W ante payload plano con tensión y corriente."""
    disp = _crear_dispositivo(tipo_instalacion="1P2W")
    payload = {"v": 220.0, "i": 2.318, "p": 500.0, "q": 100.0}
    now = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)

    lectura = TelemetriaPayloadParser.parsear_instantanea(payload, disp, now)

    assert lectura.potencia_aparente_total is not None
    assert round(lectura.potencia_aparente_total.va, 2) == 509.96
    assert lectura.fase_s.potencia_aparente is None
    assert lectura.fase_t.potencia_aparente is None


def test_payload_plano_fases_ti_rs_no_incluye_fase_t():
    """Dispositivo con fases_con_ti='R,S' excluye fase T de totales si es plano."""
    disp = _crear_dispositivo(fases_con_ti="R,S")
    payload = {"p": 500.0, "q": 100.0, "s": 510.0}
    now = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)

    lectura = TelemetriaPayloadParser.parsear_instantanea(payload, disp, now)

    assert lectura.fase_t.potencia_aparente is None
