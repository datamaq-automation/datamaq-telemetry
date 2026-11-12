"""tests/unit/test_payload_telemetria_parser_exhaustivo.py — Cobertura y casos borde en TelemetriaPayloadParser."""

from datetime import datetime, timezone

import pytest

from src.application.mappers.payload_telemetria_parser import (
    TelemetriaPayloadParser,
    _aplicar_fases_invertidas,
    _aplicar_rotacion_angulos,
    _calcular_derivadas_red,
)
from src.domain.telemetria.entities import Dispositivo, MedicionFase
from src.domain.telemetria.value_objects import (
    Corriente,
    EstadoDispositivo,
    MacAddress,
    PotenciaActiva,
    PotenciaAparente,
    PotenciaReactiva,
    SeveridadAlerta,
    Tension,
)


def _crear_dispositivo(**kwargs) -> Dispositivo:
    defaults = {
        "id": "dev-01",
        "device_uid": MacAddress("AABBCCDDEEFF"),
        "nombre": "Medidor Principal",
        "estado": EstadoDispositivo.ONLINE,
        "esta_activo": True,
        "tipo_instalacion": "3P4W",
    }
    defaults.update(kwargs)
    return Dispositivo(**defaults)


def _crear_fase(v=220.0, i=10.0, p=2200.0, q=0.0) -> MedicionFase:
    return MedicionFase(
        tension=Tension(voltios=v) if v is not None else None,
        corriente=Corriente(amperios=i) if i is not None else None,
        potencia_activa=PotenciaActiva(vatios=p) if p is not None else None,
        potencia_reactiva=PotenciaReactiva(var=q) if q is not None else None,
        potencia_aparente=PotenciaAparente(va=abs(v * i)) if v is not None and i is not None else None,
    )


# ---------------------------------------------------------------------------
# 1. Funciones auxiliares a nivel de módulo
# ---------------------------------------------------------------------------


def test_calcular_derivadas_red_monofasico():
    r = _crear_fase(220.0, 5.0)
    s = _crear_fase(None, None)
    t = _crear_fase(None, None)
    vur, v_linea, in_i, vn = _calcular_derivadas_red(r, s, t, es_monofasico=True)
    assert vur is None
    assert v_linea is None
    assert in_i is None
    assert vn is None


def test_calcular_derivadas_red_trifasico_incompleto():
    r = _crear_fase(220.0, 5.0)
    s = _crear_fase(225.0, 5.0)
    t = MedicionFase()  # sin tensión ni corriente
    vur, v_linea, _in_i, _vn = _calcular_derivadas_red(r, s, t, es_monofasico=False)
    assert vur is None
    assert v_linea is not None  # promedio de R y S * sqrt(3)


def test_calcular_derivadas_red_trifasico_completo():
    r = _crear_fase(220.0, 10.0, 2200.0, 0.0)
    s = _crear_fase(225.0, 10.0, 2250.0, 0.0)
    t = _crear_fase(218.0, 10.0, 2180.0, 0.0)
    vur, v_linea, in_i, vn = _calcular_derivadas_red(r, s, t, es_monofasico=False)
    assert vur is not None
    assert v_linea is not None
    assert in_i is not None
    assert vn is not None


def test_aplicar_fases_invertidas():
    disp = _crear_dispositivo(ct_fases_invertidas="R,T")
    r = _crear_fase(220.0, 10.0, 2200.0, 100.0)
    s = _crear_fase(220.0, 10.0, 2200.0, 100.0)
    t = _crear_fase(220.0, 10.0, 2200.0, 100.0)
    r_inv, s_inv, t_inv = _aplicar_fases_invertidas(r, s, t, disp)

    # R y T se invierten (potencia activa y reactiva negadas)
    assert r_inv.potencia_activa.vatios == -2200.0
    assert r_inv.potencia_reactiva.var == -100.0
    # S no se invierte
    assert s_inv.potencia_activa.vatios == 2200.0
    assert s_inv.potencia_reactiva.var == 100.0
    assert t_inv.potencia_activa.vatios == -2200.0


def test_aplicar_rotacion_angulos():
    disp = _crear_dispositivo(correccion_angular_fases={"R": 180.0, "S": 0.0, "T": -120.0})
    r = _crear_fase(220.0, 10.0, 2200.0, 0.0)
    s = _crear_fase(220.0, 10.0, 2200.0, 0.0)
    t = _crear_fase(220.0, 10.0, 2200.0, 0.0)
    r_rot, s_rot, t_rot = _aplicar_rotacion_angulos(r, s, t, disp)
    assert r_rot is not None
    assert s_rot is not None
    assert t_rot is not None


# ---------------------------------------------------------------------------
# 2. Extracción de fases en múltiples formatos
# ---------------------------------------------------------------------------


def test_extraer_dict_fases_phases_dict():
    payload = {"f": [{"n": "R", "v": 220}, {"n": "S", "v": 221}, {"n": "T", "v": 222}]}
    dr, ds, dt, has_dict = TelemetriaPayloadParser._extraer_dict_fases(payload)
    assert has_dict is True
    assert dr == {"n": "R", "v": 220}
    assert ds == {"n": "S", "v": 221}
    assert dt == {"n": "T", "v": 222}


def test_extraer_dict_fases_numeric_keys():
    payload = {"f": [{"n": "1", "v": 220}, {"n": "2", "v": 221}, {"n": "3", "v": 222}]}
    dr, ds, dt, has_dict = TelemetriaPayloadParser._extraer_dict_fases(payload)
    assert has_dict is True
    assert dr == {"n": "1", "v": 220}
    assert ds == {"n": "2", "v": 221}
    assert dt == {"n": "3", "v": 222}


def test_extraer_dict_fases_top_level_phase_names():
    payload = {"phase_r": {"v": 220}, "phase_s": {"v": 221}, "phase_t": {"v": 222}}
    dr, ds, dt, has_dict = TelemetriaPayloadParser._extraer_dict_fases(payload)
    assert has_dict is False
    assert dr == {"v": 220}
    assert ds == {"v": 221}
    assert dt == {"v": 222}


def test_extraer_dict_fases_top_level_fase_names():
    payload = {"fase_r": {"v": 220}, "fase_s": {"v": 221}, "fase_t": {"v": 222}}
    dr, ds, dt, has_dict = TelemetriaPayloadParser._extraer_dict_fases(payload)
    assert has_dict is False
    assert dr == {"v": 220}
    assert ds == {"v": 221}
    assert dt == {"v": 222}


def test_extraer_dict_fases_top_level_phase_numbers():
    payload = {"phase_1": {"v": 220}, "phase_2": {"v": 221}, "phase_3": {"v": 222}}
    dr, ds, dt, has_dict = TelemetriaPayloadParser._extraer_dict_fases(payload)
    assert has_dict is False
    assert dr == {"v": 220}
    assert ds == {"v": 221}
    assert dt == {"v": 222}


def test_extraer_dict_fases_single_letter_dicts():
    payload = {"r": {"v": 220}, "s": {"v": 221}, "t": {"v": 222}}
    dr, ds, dt, has_dict = TelemetriaPayloadParser._extraer_dict_fases(payload)
    assert has_dict is False
    assert dr == {"v": 220}
    assert ds == {"v": 221}
    assert dt == {"v": 222}


# ---------------------------------------------------------------------------
# 3. Extracción de totales (potencias y factor de potencia)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key,val",
    [
        ("net_active_power_W", 5000.0),
        ("m_p_tot", 5000.0),
        ("total_active_power", 5000.0),
        ("p_tot", 5000.0),
        ("P_tot", 5000.0),
    ],
)
def test_extraer_potencia_activa_total_aliases(key, val):
    p_tot = TelemetriaPayloadParser._extraer_potencia_activa_total(
        {key: val}, MedicionFase(), MedicionFase(), MedicionFase(), has_phases_dict=True
    )
    assert p_tot == 5000.0


def test_extraer_potencia_activa_total_fallback_p_plano():
    p_tot = TelemetriaPayloadParser._extraer_potencia_activa_total(
        {"p": 3500.0}, MedicionFase(), MedicionFase(), MedicionFase(), has_phases_dict=False
    )
    assert p_tot == 3500.0


def test_extraer_potencia_activa_total_suma_fases():
    r = _crear_fase(p=1000.0)
    s = _crear_fase(p=1500.0)
    t = _crear_fase(p=2000.0)
    p_tot = TelemetriaPayloadParser._extraer_potencia_activa_total({}, r, s, t, has_phases_dict=True)
    assert p_tot == 4500.0


@pytest.mark.parametrize(
    "key,val",
    [
        ("net_reactive_power_VAR", 2500.0),
        ("m_q_tot", 2500.0),
        ("total_reactive_power", 2500.0),
        ("q_tot", 2500.0),
        ("Q_tot", 2500.0),
    ],
)
def test_extraer_potencia_reactiva_total_aliases(key, val):
    q_tot = TelemetriaPayloadParser._extraer_potencia_reactiva_total(
        {key: val}, MedicionFase(), MedicionFase(), MedicionFase(), has_phases_dict=True
    )
    assert q_tot == 2500.0


def test_extraer_potencia_reactiva_total_suma_fases():
    r = _crear_fase(q=300.0)
    s = _crear_fase(q=400.0)
    t = _crear_fase(q=500.0)
    q_tot = TelemetriaPayloadParser._extraer_potencia_reactiva_total({}, r, s, t, has_phases_dict=True)
    assert q_tot == 1200.0


@pytest.mark.parametrize(
    "key,val",
    [
        ("net_apparent_power_VA", 6000.0),
        ("m_s_tot", 6000.0),
        ("total_apparent_power", 6000.0),
        ("s_tot", 6000.0),
        ("S_tot", 6000.0),
    ],
)
def test_extraer_potencia_aparente_total_aliases(key, val):
    s_tot = TelemetriaPayloadParser._extraer_potencia_aparente_total(
        {key: val}, MedicionFase(), MedicionFase(), MedicionFase(), has_phases_dict=True
    )
    assert s_tot == 6000.0


def test_extraer_potencia_aparente_total_suma_fases():
    r = _crear_fase(v=220.0, i=10.0)  # s=2200
    s = _crear_fase(v=220.0, i=10.0)  # s=2200
    t = _crear_fase(v=220.0, i=10.0)  # s=2200
    s_tot = TelemetriaPayloadParser._extraer_potencia_aparente_total({}, r, s, t, has_phases_dict=True)
    assert s_tot == 6600.0


@pytest.mark.parametrize(
    "key,val",
    [
        ("power_factor", 0.95),
        ("m_pf_tot", 0.95),
        ("total_power_factor", 0.95),
        ("fp_tot", 0.95),
        ("pf_tot", 0.95),
    ],
)
def test_extraer_fp_total_aliases(key, val):
    fp_tot = TelemetriaPayloadParser._extraer_fp_total({key: val}, 5000.0, 5263.0, has_phases_dict=True)
    assert fp_tot == 0.95


def test_extraer_fp_total_calculado_de_p_y_s():
    fp_tot = TelemetriaPayloadParser._extraer_fp_total({}, p_tot=4000.0, s_tot=5000.0, has_phases_dict=True)
    assert fp_tot == 0.8


def test_extraer_fp_total_division_por_cero_s_cero():
    fp_tot = TelemetriaPayloadParser._extraer_fp_total({}, p_tot=0.0, s_tot=0.0, has_phases_dict=True)
    assert fp_tot is None


# ---------------------------------------------------------------------------
# 4. Parseo de instantáneas y casos borde
# ---------------------------------------------------------------------------


def test_parsear_instantanea_trifasica_completa():
    payload = {
        "timestamp": 1788303000,
        "phases": {
            "R": {"v": 220.0, "i": 10.0, "p": 2200.0, "q": 0.0},
            "S": {"v": 220.0, "i": 10.0, "p": 2200.0, "q": 0.0},
            "T": {"v": 220.0, "i": 10.0, "p": 2200.0, "q": 0.0},
        },
        "total": {"net_active_power_W": 6600.0, "power_factor": 1.0},
    }
    disp = _crear_dispositivo()
    now = datetime.now(timezone.utc)
    lectura = TelemetriaPayloadParser.parsear_instantanea(payload, disp, now)

    assert lectura.dispositivo_id == "dev-01"
    assert lectura.potencia_activa_total.vatios == 6600.0
    assert lectura.factor_potencia_total.valor == 1.0
    assert lectura.desbalance_tension_porcentaje == 0.0


def test_parsear_instantanea_con_ti_invertido_y_rotacion():
    disp = _crear_dispositivo(
        invertido=True,
        orden_fases="S,R,T",
        ct_fases_invertidas="R",
        correccion_angular_fases={"R": 180.0},
    )
    payload = {
        "timestamp": 1788303000,
        "phases": {
            "R": {"v": 220.0, "i": 10.0, "p": 2200.0, "q": 0.0},
            "S": {"v": 220.0, "i": 10.0, "p": 2200.0, "q": 0.0},
            "T": {"v": 220.0, "i": 10.0, "p": 2200.0, "q": 0.0},
        },
    }
    now = datetime.now(timezone.utc)
    lectura = TelemetriaPayloadParser.parsear_instantanea(payload, disp, now)
    assert lectura.dispositivo_id == "dev-01"
    assert lectura.fase_r is not None


def test_parsear_instantanea_demandas_cero_sin_division_por_cero():
    payload = {
        "timestamp": 1788303000,
        "phases": {
            "R": {"v": 0.0, "i": 0.0, "p": 0.0, "q": 0.0},
            "S": {"v": 0.0, "i": 0.0, "p": 0.0, "q": 0.0},
            "T": {"v": 0.0, "i": 0.0, "p": 0.0, "q": 0.0},
        },
        "total": {"net_active_power_W": 0.0, "net_apparent_power_VA": 0.0},
    }
    disp = _crear_dispositivo()
    now = datetime.now(timezone.utc)
    lectura = TelemetriaPayloadParser.parsear_instantanea(payload, disp, now)

    assert lectura.potencia_activa_total.vatios == 0.0
    assert lectura.desbalance_tension_porcentaje is None


# ---------------------------------------------------------------------------
# 5. Acumulados, Logs de Estado y Eventos
# ---------------------------------------------------------------------------


def test_parsear_acumulado_con_orden_string():
    payload = {
        "total": {"import_active_energy_Wh": 500000},
        "phases": {
            "R": {"import_active_energy_Wh": 100000},
            "S": {"import_active_energy_Wh": 200000},
            "T": {"import_active_energy_Wh": 200000},
        },
    }
    now = datetime.now(timezone.utc)
    acum = TelemetriaPayloadParser.parsear_acumulado(
        payload,
        dispositivo_id="dev-01",
        recorded_at=now,
        orden_fases="S, R, T",
        invertido=True,
    )
    assert acum.dispositivo_id == "dev-01"


def test_parsear_acumulado_con_orden_lista():
    payload = {"total": {"import_active_energy_Wh": 500000}}
    now = datetime.now(timezone.utc)
    acum = TelemetriaPayloadParser.parsear_acumulado(
        payload,
        dispositivo_id="dev-01",
        recorded_at=now,
        orden_fases=["T", "S", "R"],
    )
    assert acum.dispositivo_id == "dev-01"


def test_parsear_log_estado():
    payload = {
        "uptime": 12345,
        "wifi_sta": {"dbm": -65, "quality": 80, "ip": "192.168.1.50"},
        "device_info": {"model": "PM-WIFI"},
    }
    now = datetime.now(timezone.utc)
    log = TelemetriaPayloadParser.parsear_log_estado(payload, "dev-01", now)

    assert log.dispositivo_id == "dev-01"
    assert log.wifi_rssi_dbm == -65
    assert log.wifi_calidad == 80
    assert log.direccion_ip == "192.168.1.50"
    assert log.tiempo_activo_segundos == 12345


def test_parsear_alerta_evento():
    payload = {"event": "Falla fase R", "val": 123}
    alerta = TelemetriaPayloadParser.parsear_alerta_evento(payload, "dev-01")

    assert alerta.dispositivo_id == "dev-01"
    assert alerta.tipo_alerta == "EVENTO_DISPOSITIVO"
    assert alerta.severidad == SeveridadAlerta.INFO
    assert "Falla fase R" in alerta.mensaje
