"""tests/unit/test_monitor_lag_telemetria.py

Pruebas unitarias para MonitorLagTelemetriaService (#201, #204).
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from src.application.services.monitor_lag_telemetria import (
    UMBRAL_LAG_ADVERTENCIA_SEGUNDOS,
    VENTANA_CADUCIDAD_ESTADO_SEGUNDOS,
    MonitorLagTelemetriaService,
    get_monitor_lag_telemetria,
)
from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress


def test_monitor_lag_calculo_basico():
    monitor = MonitorLagTelemetriaService()
    t_recepcion = datetime(2026, 11, 20, 15, 30, 0, tzinfo=timezone.utc)
    t_muestra = datetime(2026, 11, 20, 15, 20, 0, tzinfo=timezone.utc)  # 10 min antes (600s)

    lag = monitor.registrar_muestra(
        dispositivo_id="disp-1",
        device_uid="00:11:22:33:44:55",
        recorded_at=t_muestra,
        hora_recepcion=t_recepcion,
    )
    assert lag == 600.0
    assert monitor.obtener_lag_dispositivo("00:11:22:33:44:55") == 600.0


def test_monitor_lag_tolera_fechas_naive():
    monitor = MonitorLagTelemetriaService()
    t_recepcion = datetime(2026, 11, 20, 15, 30, 0)  # naive
    t_muestra = datetime(2026, 11, 20, 15, 25, 0)  # naive (5 min = 300s)

    lag = monitor.registrar_muestra(
        dispositivo_id="disp-2",
        device_uid="00:11:22:33:44:66",
        recorded_at=t_muestra,
        hora_recepcion=t_recepcion,
    )
    assert lag == 300.0


def test_monitor_lag_no_negativo_por_desfase_reloj():
    monitor = MonitorLagTelemetriaService()
    t_recepcion = datetime(2026, 11, 20, 15, 0, 0, tzinfo=timezone.utc)
    t_muestra = datetime(2026, 11, 20, 15, 0, 10, tzinfo=timezone.utc)  # 10s en el futuro

    lag = monitor.registrar_muestra(
        dispositivo_id="disp-futuro",
        device_uid="00:11:22:33:44:77",
        recorded_at=t_muestra,
        hora_recepcion=t_recepcion,
    )
    assert lag == 0.0


def test_monitor_lag_deteccion_critico():
    monitor = MonitorLagTelemetriaService()
    t_recepcion = datetime(2026, 11, 20, 16, 0, 0, tzinfo=timezone.utc)
    # 20 min de lag (1200s > 900s)
    t_critico = t_recepcion - timedelta(seconds=1200)
    # 5 min de lag (300s < 900s)
    t_normal = t_recepcion - timedelta(seconds=300)

    monitor.registrar_muestra("d1", "00:11:22:33:44:01", t_critico, hora_recepcion=t_recepcion)
    monitor.registrar_muestra("d2", "00:11:22:33:44:02", t_normal, hora_recepcion=t_recepcion)

    criticos = monitor.dispositivos_con_lag_critico(
        umbral_segundos=UMBRAL_LAG_ADVERTENCIA_SEGUNDOS,
        ventana_caducidad_segundos=VENTANA_CADUCIDAD_ESTADO_SEGUNDOS,
        ahora=t_recepcion,
    )
    assert len(criticos) == 1
    assert criticos[0]["device_uid"] == "001122334401"
    assert criticos[0]["lag_segundos"] == 1200.0

    resumen = monitor.obtener_resumen_salud(ahora=t_recepcion)
    assert resumen["dispositivos_con_lag"] == 1
    assert resumen["lag_maximo_segundos"] == 1200.0
    assert resumen["umbral_advertencia_segundos"] == UMBRAL_LAG_ADVERTENCIA_SEGUNDOS
    assert "001122334401" in resumen["dispositivos_afectados"]


def test_monitor_lag_caducidad_ventana():
    monitor = MonitorLagTelemetriaService()
    t_antiguo = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)
    # Muestra recibida hace 3 horas (> 2 horas = 7200s ventana caducidad)
    t_muestra = t_antiguo - timedelta(seconds=1500)
    monitor.registrar_muestra("d-viejo", "mac-viejo", t_muestra, hora_recepcion=t_antiguo)

    # Evaluación: dado que t_antiguo fue hace muchas horas respecto a datetime.now(utc), caduca
    criticos = monitor.dispositivos_con_lag_critico(
        umbral_segundos=900.0,
        ventana_caducidad_segundos=3600.0,  # 1 hora
    )
    assert len(criticos) == 0


def test_singleton_y_limpiar():
    instancia1 = get_monitor_lag_telemetria()
    instancia2 = get_monitor_lag_telemetria()
    assert instancia1 is instancia2

    instancia1.registrar_muestra("d1", "mac1", datetime.now(timezone.utc))
    assert instancia1.obtener_lag_dispositivo("mac1") is not None

    instancia1.limpiar_para_tests()
    assert instancia1.obtener_lag_dispositivo("mac1") is None


def test_ingestar_telemetria_registra_lag_y_emite_warning():
    """IngestarTelemetriaUseCase debe registrar lag en el monitor y advertir si supera el umbral."""
    monitor = get_monitor_lag_telemetria()
    monitor.limpiar_para_tests()

    logger_mock = MagicMock()
    repo_disp = MagicMock()
    repo_telem = MagicMock()

    use_case = IngestarTelemetriaUseCase(
        repo_dispositivos=repo_disp,
        repo_telemetria=repo_telem,
        publicador=None,
        logger=logger_mock,
        granularidad_segundos=0,
    )

    disp = Dispositivo(
        id="dev-lag-test",
        device_uid=MacAddress("00:11:22:33:44:55"),
        nombre="Medidor Lag",
        estado=EstadoDispositivo.ONLINE,
    )

    # 1. Telemetría instantánea con lag normal (30s)
    ahora = datetime.now(timezone.utc)
    t_normal = ahora - timedelta(seconds=30)
    payload_inst = {
        "v1": 220.0,
        "i1": 10.0,
        "p1": 2200.0,
        "fp1": 1.0,
        "freq": 50.0,
    }

    use_case._procesar_instantanea(
        topico="powermeter/001122334455/inst",
        mac_raw="001122334455",
        payload=payload_inst,
        dispositivo=disp,
        recorded_at=t_normal,
    )

    lag_registrado = monitor.obtener_lag_dispositivo("00:11:22:33:44:55")
    assert lag_registrado is not None
    assert 25.0 <= lag_registrado <= 35.0

    # No debe haberse emitido warning
    warning_calls = [
        c for c in logger_mock.warning.call_args_list if c.args and c.args[0] == "telemetria_recibida_con_lag"
    ]
    assert len(warning_calls) == 0

    # Debe incluirse lag_segundos en info
    info_calls = [
        c for c in logger_mock.info.call_args_list if c.args and c.args[0] == "telemetria_instantanea_procesada"
    ]
    assert len(info_calls) == 1
    assert "lag_segundos" in info_calls[0].kwargs

    # 2. Telemetría con lag crítico (>900s, ej: 1200s = 20 min)
    t_critico = ahora - timedelta(seconds=1200)
    use_case._procesar_instantanea(
        topico="powermeter/001122334455/inst",
        mac_raw="001122334455",
        payload=payload_inst,
        dispositivo=disp,
        recorded_at=t_critico,
    )

    warning_calls_critico = [
        c for c in logger_mock.warning.call_args_list if c.args and c.args[0] == "telemetria_recibida_con_lag"
    ]
    assert len(warning_calls_critico) == 1
    assert warning_calls_critico[0].kwargs["device_uid"] == disp.device_uid.valor
    assert warning_calls_critico[0].kwargs["lag_segundos"] >= 1195.0


def test_resumen_cuenta_los_dispositivos_que_reportan_en_la_ventana():
    monitor = MonitorLagTelemetriaService()
    ahora = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    assert monitor.obtener_resumen_salud(ahora=ahora)["dispositivos_reportando"] == 0

    monitor.registrar_muestra("d1", "AA", ahora, hora_recepcion=ahora)
    monitor.registrar_muestra("d2", "BB", ahora - timedelta(hours=3), hora_recepcion=ahora - timedelta(hours=3))

    assert monitor.obtener_resumen_salud(ahora=ahora)["dispositivos_reportando"] == 1
