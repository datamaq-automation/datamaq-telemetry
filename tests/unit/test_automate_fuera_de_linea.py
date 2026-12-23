"""tests/unit/test_automate_fuera_de_linea.py — Estado fuera de línea del Automate sin tráfico (issue #291, punto 6).

El monitor de salud marca OFFLINE a todo dispositivo que supera el plazo sin telemetría, Automate incluido. Cada
mensaje del equipo (incluido `status`) renueva el heartbeat. Sin tráfico, el equipo queda fuera de línea y se
genera la alerta de comunicación.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from src.application.use_cases.monitorear_salud_dispositivos import MonitorearSaludDispositivosUseCase
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress, ReglaAlertaConectividad

AHORA = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)
PLAZO_S = 900


def _automate(visto_hace_s: int) -> Dispositivo:
    return Dispositivo(
        id="auto-uuid-1",
        device_uid=MacAddress("112233445566"),
        nombre="Automate-5566",
        modelo="Automate24V4M",
        estado=EstadoDispositivo.ONLINE,
        visto_por_ultima_vez=AHORA - timedelta(seconds=visto_hace_s),
    )


def _monitor(dispositivo: Dispositivo):
    repo_disp = MagicMock()
    repo_disp.listar.return_value = [dispositivo]
    repo_tel = MagicMock()
    repo_tel.listar_alertas.return_value = []
    monitor = MonitorearSaludDispositivosUseCase(
        repo_dispositivos=repo_disp,
        repo_telemetria=repo_tel,
        regla=ReglaAlertaConectividad(timeout_segundos=PLAZO_S, segundos_para_alertar=PLAZO_S),
    )
    return monitor, repo_disp, repo_tel


def test_automate_sin_trafico_pasa_a_fuera_de_linea_y_genera_alerta() -> None:
    automate = _automate(visto_hace_s=PLAZO_S + 60)
    monitor, repo_disp, repo_tel = _monitor(automate)

    alertas = monitor.ejecutar(AHORA)

    assert automate.estado == EstadoDispositivo.OFFLINE
    repo_disp.actualizar_heartbeat.assert_called_once()
    assert len(alertas) == 1
    repo_tel.guardar_alerta.assert_called_once()


def test_automate_con_trafico_reciente_sigue_en_linea() -> None:
    automate = _automate(visto_hace_s=120)
    monitor, _, _ = _monitor(automate)

    alertas = monitor.ejecutar(AHORA)

    assert automate.estado == EstadoDispositivo.ONLINE
    assert alertas == []


def test_el_plazo_se_mide_desde_el_ultimo_mensaje_del_equipo() -> None:
    # Justo en el límite no alcanza: hace falta superarlo.
    automate = _automate(visto_hace_s=PLAZO_S)
    monitor, _, _ = _monitor(automate)

    assert monitor.ejecutar(AHORA) == []
    assert automate.estado == EstadoDispositivo.ONLINE
