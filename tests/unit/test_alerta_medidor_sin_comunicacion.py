"""tests/unit/test_alerta_medidor_sin_comunicacion.py — Tests con fakes para alerta offline (#19)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.application.use_cases.monitorear_salud_dispositivos import (
    MonitorearSaludDispositivosUseCase,
)
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.ports import NotificadorAlertasPort
from src.domain.telemetria.value_objects import (
    EstadoAvisoCorte,
    EstadoDispositivo,
    MacAddress,
    ReglaAlertaConectividad,
    ResultadoEnvioCorreo,
)
from src.infrastructure.fastapi import vigilancia_conectividad
from src.infrastructure.settings.config import Settings
from tests.fakes.telemetria import FakeAvisosCorteRepo, FakeDispositivosRepo, FakeTelemetriaRepo


class _FakeNotificador(NotificadorAlertasPort):
    def __init__(self) -> None:
        self.criticas: list[tuple[str, str, list[str]]] = []
        self.recuperaciones: list[tuple[str, str, list[str]]] = []

    def notificar_alerta_critica(self, alerta, dispositivo, destinatarios) -> bool:
        raise AssertionError("el monitor no usa el correo de calidad de energía")

    def enviar_aviso_corte(self, avisos, destinatarios) -> ResultadoEnvioCorreo:
        for alerta, dispositivo in avisos:
            es_corte = alerta.aviso_correo is EstadoAvisoCorte.CORTE_PENDIENTE
            texto = alerta.mensaje if es_corte else alerta.observaciones or ""
            (self.criticas if es_corte else self.recuperaciones).append((dispositivo.id, texto, list(destinatarios)))
        return ResultadoEnvioCorreo.ENVIADO


def _resetear_monitor() -> None:
    MonitorearSaludDispositivosUseCase.configurar_notificador(None, [])
    MonitorearSaludDispositivosUseCase._cooldown_notificaciones.limpiar()


def test_punto_1_texto_alerta_buenos_aires_sin_uid_ni_emoji():
    _resetear_monitor()
    repo_dev = FakeDispositivosRepo()
    repo_tel = FakeTelemetriaRepo()
    # 2026-12-15 00:35 UTC == 2026-12-14 21:35 America/Argentina/Buenos_Aires
    ultimo_dato = datetime(2026, 12, 15, 0, 35, tzinfo=timezone.utc)
    ahora = ultimo_dato + timedelta(minutes=20)
    dev = Dispositivo(
        id="dev-upp-1",
        device_uid=MacAddress("AABBCCDDEEFF"),
        nombre="Medidor UPP General",
        estado=EstadoDispositivo.ONLINE,
        visto_por_ultima_vez=ultimo_dato,
        esta_activo=True,
    )
    repo_dev.guardar(dev)

    monitor = MonitorearSaludDispositivosUseCase(
        repo_dispositivos=repo_dev,
        repo_telemetria=repo_tel,
        repo_avisos=FakeAvisosCorteRepo(repo_tel),
        regla=ReglaAlertaConectividad(timeout_segundos=900, segundos_para_alertar=900),
        generar_alerta=True,
    )
    alertas = monitor.ejecutar(ahora=ahora)
    assert len(alertas) == 1
    assert alertas[0].mensaje == "Medidor sin comunicación desde las 21:35 del 14/12"
    assert "AABBCCDDEEFF" not in alertas[0].mensaje
    assert "🚨" not in alertas[0].mensaje


def test_punto_2_configura_notificador_offline_con_destinatarios_propios():
    _resetear_monitor()
    fake_notif = _FakeNotificador()
    fake_factory = MagicMock()
    fake_factory.notificador_alertas.return_value = fake_notif

    settings = Settings(
        ALERTAS_EMAIL_DESTINATARIOS="noc@datamaq.com.ar",
        ALERTAS_OFFLINE_DESTINATARIOS="dueno@datamaq.com.ar, ops@datamaq.com.ar",
    )
    vigilancia_conectividad.configurar_notificador_offline(settings, notificadores_factory=fake_factory)

    assert MonitorearSaludDispositivosUseCase._notificador is fake_notif
    assert MonitorearSaludDispositivosUseCase._destinatarios == ["dueno@datamaq.com.ar", "ops@datamaq.com.ar"]
    _resetear_monitor()


def test_punto_3_un_aviso_al_abrir_otro_al_volver_y_resolucion_automatica():
    _resetear_monitor()
    notif = _FakeNotificador()
    MonitorearSaludDispositivosUseCase.configurar_notificador(notif, ["dueno@datamaq.com.ar"])

    repo_dev = FakeDispositivosRepo()
    repo_tel = FakeTelemetriaRepo()
    mac_str = "F8B3B7005307"
    usecase_ingesta = IngestarTelemetriaUseCase(
        repo_dispositivos=repo_dev,
        repo_telemetria=repo_tel,
        granularidad_segundos=0,
    )
    t0 = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
    usecase_ingesta.ejecutar(
        f"m/wifi/{mac_str}/inst",
        {
            "device_info": {"mac": mac_str, "model": "SmartPlus"},
            "timestamp": t0.isoformat(),
            "phase_r": {"v": 220.0, "i": 10.0, "p": 2200.0, "pf": 0.98},
        },
        hora_recepcion=t0,
    )
    dev = repo_dev.obtener_por_uid(MacAddress(mac_str))
    assert dev is not None
    dev.visto_por_ultima_vez = t0
    repo_dev.guardar(dev)

    monitor = MonitorearSaludDispositivosUseCase(
        repo_dispositivos=repo_dev,
        repo_telemetria=repo_tel,
        repo_avisos=FakeAvisosCorteRepo(repo_tel),
        regla=ReglaAlertaConectividad(timeout_segundos=900, segundos_para_alertar=900),
        generar_alerta=True,
    )
    # Dos vueltas del monitor mientras está offline -> 1 alerta y 1 aviso
    assert len(monitor.ejecutar(ahora=t0 + timedelta(minutes=20))) == 1
    assert len(monitor.ejecutar(ahora=t0 + timedelta(minutes=21))) == 0
    assert len(notif.criticas) == 1
    assert len(notif.recuperaciones) == 0

    # El equipo vuelve a transmitir -> se resuelve la alerta con hora de vuelta y avisa 1 vez
    t_vuelta = datetime(2026, 12, 21, 13, 15, tzinfo=timezone.utc)  # 10:15 ART del 21/12
    usecase_ingesta.ejecutar(
        f"m/wifi/{mac_str}/inst",
        {
            "device_info": {"mac": mac_str, "model": "SmartPlus"},
            "timestamp": t_vuelta.isoformat(),
            "phase_r": {"v": 220.0, "i": 10.0, "p": 2200.0, "pf": 0.98},
        },
        hora_recepcion=t_vuelta,
    )
    assert notif.recuperaciones == []  # la ingesta no cierra la alerta ni manda correos
    monitor.ejecutar(ahora=t_vuelta + timedelta(minutes=1))
    assert repo_tel.listar_alertas(dispositivo_id=dev.id, solo_abiertas=True) == []
    alertas_resueltas = [
        a for a in repo_tel.listar_alertas(dispositivo_id=dev.id, solo_abiertas=False) if a.esta_resuelta
    ]
    assert len(alertas_resueltas) >= 1
    assert alertas_resueltas[0].resuelta_en == t_vuelta
    assert "10:15 del 21/12" in (alertas_resueltas[0].observaciones or "")
    monitor.ejecutar(ahora=t_vuelta + timedelta(minutes=2))
    assert len(notif.recuperaciones) == 1
    _resetear_monitor()


def test_punto_4_no_alerta_desactivados_ni_equipos_que_nunca_transmitieron():
    _resetear_monitor()
    notif = _FakeNotificador()
    MonitorearSaludDispositivosUseCase.configurar_notificador(notif, ["dueno@datamaq.com.ar"])

    repo_dev = FakeDispositivosRepo()
    repo_tel = FakeTelemetriaRepo()
    ahora = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)

    dev_inactivo = Dispositivo(
        id="dev-inactivo",
        device_uid=MacAddress("112233445566"),
        nombre="Inactivo",
        estado=EstadoDispositivo.ONLINE,
        visto_por_ultima_vez=ahora - timedelta(hours=2),
        esta_activo=False,
    )
    dev_nunca = Dispositivo(
        id="dev-nunca",
        device_uid=MacAddress("10521C89AEF0"),
        nombre="Automate MadyGraf",
        estado=EstadoDispositivo.OFFLINE,
        visto_por_ultima_vez=None,
        esta_activo=True,
    )
    repo_dev.guardar(dev_inactivo)
    repo_dev.guardar(dev_nunca)

    monitor = MonitorearSaludDispositivosUseCase(
        repo_dispositivos=repo_dev,
        repo_telemetria=repo_tel,
        repo_avisos=FakeAvisosCorteRepo(repo_tel),
        regla=ReglaAlertaConectividad(timeout_segundos=900, segundos_para_alertar=900),
        generar_alerta=True,
    )
    assert monitor.ejecutar(ahora=ahora) == []
    assert notif.criticas == []
    _resetear_monitor()


def test_punto_5_primera_activacion_offline_genera_una_sola_alerta_y_un_aviso():
    _resetear_monitor()
    notif = _FakeNotificador()
    MonitorearSaludDispositivosUseCase.configurar_notificador(notif, ["dueno@datamaq.com.ar"])

    repo_dev = FakeDispositivosRepo()
    repo_tel = FakeTelemetriaRepo()
    ahora = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)

    # Equipo que ya estaba OFFLINE cuando se activa DISPOSITIVO_OFFLINE_ALERTA_HABILITADA
    dev_ya_offline = Dispositivo(
        id="dev-upp-offline",
        device_uid=MacAddress("AA11BB22CC33"),
        nombre="UPP TGBT",
        estado=EstadoDispositivo.OFFLINE,
        visto_por_ultima_vez=ahora - timedelta(hours=4),
        esta_activo=True,
    )
    repo_dev.guardar(dev_ya_offline)

    monitor = MonitorearSaludDispositivosUseCase(
        repo_dispositivos=repo_dev,
        repo_telemetria=repo_tel,
        repo_avisos=FakeAvisosCorteRepo(repo_tel),
        regla=ReglaAlertaConectividad(timeout_segundos=900, segundos_para_alertar=900),
        generar_alerta=True,
    )
    assert len(monitor.ejecutar(ahora=ahora)) == 1
    assert len(monitor.ejecutar(ahora=ahora + timedelta(minutes=1))) == 0
    assert len(monitor.ejecutar(ahora=ahora + timedelta(minutes=2))) == 0
    assert len(notif.criticas) == 1
    _resetear_monitor()


def test_punto_6_dispositivo_offline_alerta_habilitada_sigue_false_por_defecto():
    campos = Settings.model_fields
    assert campos["DISPOSITIVO_OFFLINE_ALERTA_HABILITADA"].default is False
    assert campos["ALERTAS_OFFLINE_DESTINATARIOS"].default == ""
