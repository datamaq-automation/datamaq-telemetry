"""tests/unit/test_aviso_corte_por_gateway.py — El corte se avisa a las 2 horas y una vez por gateway (#323)."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.application.use_cases.ingesta.ingestar_pro15 import IngestarPro15UseCase
from src.application.use_cases.ingesta.resolvedor_dispositivo import ResolvedorDispositivoIngesta
from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.application.use_cases.monitorear_salud_dispositivos import MonitorearSaludDispositivosUseCase
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.ports import NotificadorAlertasPort
from src.domain.telemetria.value_objects import (
    EstadoDispositivo,
    MacAddress,
    ReglaAlertaConectividad,
    ResultadoEnvioCorreo,
)
from src.infrastructure.auth.mensaje_corte import construir_mensaje_corte
from src.infrastructure.paho_mqtt.mqtt_listener import MQTTListener, _ContextoDespachoMQTT, _despachar_mensaje_mqtt
from src.infrastructure.settings.config import Settings
from tests.fakes.telemetria import FakeAvisosCorteRepo, FakeDispositivosRepo, FakeTelemetriaRepo

MAC = "8C8C29005309"
T0 = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)  # 09:00 en Buenos Aires


def _min(minutos: float) -> datetime:
    return T0 + timedelta(minutes=minutos)


class _Correo(NotificadorAlertasPort):
    """Arma el mensaje real y lo guarda como (asunto, cuerpo)."""

    def __init__(self) -> None:
        self.mensajes: list[tuple[str, str]] = []
        self.resultado = ResultadoEnvioCorreo.ENVIADO

    def notificar_alerta_critica(self, alerta, dispositivo, destinatarios) -> bool:
        raise AssertionError("no corresponde a un corte")

    def enviar_aviso_corte(self, avisos, destinatarios) -> ResultadoEnvioCorreo:
        if self.resultado is ResultadoEnvioCorreo.ENVIADO:
            msg = construir_mensaje_corte(avisos, destinatarios, "no-reply@example.com")
            self.mensajes.append((msg["Subject"], msg.get_content()))
        return self.resultado

    @property
    def asuntos(self) -> list[str]:
        return [asunto for asunto, _ in self.mensajes]


class _Planta:
    """Un gateway con dos medidores internos, como el Pro15 de dos trafos."""

    def __init__(self) -> None:
        self.dispositivos = FakeDispositivosRepo()
        self.telemetria = FakeTelemetriaRepo()
        self.correo = _Correo()
        self.trafo_1 = self._equipo("trafo-1", MAC, 0)
        self.trafo_2 = self._equipo("trafo-2", MAC, 1)

    def _equipo(self, id_: str, mac: str, medidor_id: int) -> Dispositivo:
        dev = Dispositivo(
            id=id_,
            device_uid=MacAddress(mac),
            medidor_id=medidor_id,
            nombre=id_,
            estado=EstadoDispositivo.ONLINE,
            visto_por_ultima_vez=T0,
        )
        self.dispositivos.guardar(dev)
        return dev

    def monitor(self, minuto: float) -> None:
        MonitorearSaludDispositivosUseCase(
            self.dispositivos,
            self.telemetria,
            regla=ReglaAlertaConectividad(timeout_segundos=900),
            repo_avisos=FakeAvisosCorteRepo(self.telemetria),
        ).ejecutar(ahora=_min(minuto))

    def monitor_entre(self, desde: int, hasta: int) -> None:
        for minuto in range(desde, hasta + 1):
            self.monitor(minuto)


@pytest.fixture
def planta():
    ResolvedorDispositivoIngesta.limpiar_cache()
    MonitorearSaludDispositivosUseCase._cooldown_notificaciones.limpiar()
    p = _Planta()
    MonitorearSaludDispositivosUseCase.configurar_notificador(p.correo, ["dueno@example.com"])
    yield p
    MonitorearSaludDispositivosUseCase.configurar_notificador(None, [])
    MonitorearSaludDispositivosUseCase._cooldown_notificaciones.limpiar()
    ResolvedorDispositivoIngesta.limpiar_cache()


def test_un_corte_de_1_h_59_no_abre_alerta_ni_avisa_la_vuelta(planta):
    planta.monitor(20)
    assert planta.trafo_1.estado == EstadoDispositivo.OFFLINE  # en la app, a los 15 minutos como siempre
    planta.monitor(119)
    planta.trafo_1.visto_por_ultima_vez = planta.trafo_2.visto_por_ultima_vez = _min(119.5)
    planta.monitor_entre(120, 140)
    assert planta.telemetria.alertas == []
    assert planta.correo.mensajes == []


def test_un_corte_de_2_h_01_avisa_una_vez_con_los_dos_equipos_y_una_vez_la_vuelta(planta):
    planta.monitor_entre(115, 130)
    assert planta.correo.asuntos == ["2 medidores sin comunicación — trafo-1, trafo-2"]
    assert planta.correo.mensajes[0][1].count("Medidor sin comunicación desde las 09:00 del 21/12") == 2

    planta.trafo_1.visto_por_ultima_vez = planta.trafo_2.visto_por_ultima_vez = _min(135)
    planta.monitor_entre(135, 145)
    assert planta.correo.asuntos[1:] == ["[RESUELTA] 2 medidores volvieron a transmitir — trafo-1, trafo-2"]


def test_si_el_ultimo_dato_de_cada_equipo_tiene_otra_hora_igual_sale_un_solo_correo(planta):
    planta.trafo_2.visto_por_ultima_vez = _min(6)
    planta.monitor_entre(110, 125)
    assert planta.correo.mensajes == []  # el gateway transmitió hasta el minuto 6
    planta.monitor_entre(126, 140)
    assert len(planta.correo.mensajes) == 1
    cuerpo = planta.correo.mensajes[0][1]
    assert "trafo-1: Medidor sin comunicación desde las 09:00" in cuerpo
    assert "trafo-2: Medidor sin comunicación desde las 09:06" in cuerpo


def test_si_vuelven_con_minutos_de_diferencia_la_vuelta_se_avisa_una_vez(planta):
    planta.monitor(121)
    planta.trafo_1.visto_por_ultima_vez = _min(130)
    planta.monitor_entre(130, 134)
    assert len(planta.correo.mensajes) == 1  # falta el otro equipo
    planta.trafo_2.visto_por_ultima_vez = _min(135)
    planta.monitor_entre(135, 140)
    assert planta.correo.asuntos[1:] == ["[RESUELTA] 2 medidores volvieron a transmitir — trafo-1, trafo-2"]


def test_si_un_equipo_no_vuelve_la_vuelta_del_otro_se_avisa_a_los_15_minutos(planta):
    planta.monitor(121)
    for minuto in range(130, 150):
        planta.trafo_1.visto_por_ultima_vez = _min(minuto)
        planta.monitor(minuto)
    assert planta.correo.asuntos[1:] == ["[RESUELTA] Medidor volvió a transmitir — trafo-1"]


def test_si_calla_un_solo_equipo_del_gateway_se_avisa_solo_ese(planta):
    for minuto in range(100, 140):
        planta.trafo_1.visto_por_ultima_vez = _min(minuto)
        planta.monitor(minuto)
    assert planta.correo.asuntos == ["Medidor sin comunicación — trafo-2"]


def test_dos_gateways_dan_dos_correos(planta):
    planta._equipo("upp", "AABBCCDDEEFF", 0)
    planta.monitor_entre(120, 125)
    assert sorted(planta.correo.asuntos) == [
        "2 medidores sin comunicación — trafo-1, trafo-2",
        "Medidor sin comunicación — upp",
    ]


def test_con_el_correo_caido_se_reintenta_y_sale_un_solo_correo_por_gateway(planta):
    planta.correo.resultado = ResultadoEnvioCorreo.SIN_SERVIDOR
    planta.monitor_entre(120, 130)
    planta.trafo_1.visto_por_ultima_vez = planta.trafo_2.visto_por_ultima_vez = _min(131)
    planta.monitor(131)
    planta.correo.resultado = ResultadoEnvioCorreo.ENVIADO
    planta.monitor_entre(132, 140)
    assert planta.correo.asuntos == [
        "[RESUELTA] 2 medidores estuvieron sin comunicación y volvieron a transmitir — trafo-1, trafo-2"
    ]


def test_un_reenvio_de_datos_viejos_cuenta_por_la_hora_en_que_llega(planta):
    """A los 130 minutos llegan juntos datos de hace horas: el gateway volvió a las 11:10, no a la hora del dato."""
    planta.monitor(121)
    telemetria = IngestarTelemetriaUseCase(planta.dispositivos, planta.telemetria, granularidad_segundos=0)
    pro15 = IngestarPro15UseCase(planta.dispositivos, planta.telemetria, telemetria=telemetria)
    lectura = [{"v": 220.0, "i": 10.0, "p": 2200.0, "pf": 0.98}]
    bloques = [{"id": medidor, "t": _min(10 * n).isoformat(), "f": lectura} for n in (1, 2, 3) for medidor in (0, 1)]
    pro15.ejecutar(f"pro15/{MAC}/inst/v1", bloques, hora_recepcion=_min(130))

    assert all(not a.esta_resuelta for a in planta.telemetria.alertas)  # la ingesta no la cierra
    planta.monitor_entre(131, 135)
    perdidas = [a for a in planta.telemetria.alertas if a.categoria == "CONECTIVIDAD"]
    assert len(perdidas) == 2  # ni se abrieron otras
    assert all(a.resuelta_en == _min(130) for a in perdidas)
    assert all("a las 11:10 del 21/12" in (a.observaciones or "") for a in perdidas)
    assert len(planta.correo.mensajes) == 2


def _listener(planta: _Planta) -> MQTTListener:
    """El listener real, con repositorios en memoria y sin hilos."""
    listener = MQTTListener.__new__(MQTTListener)
    listener.settings = Settings()
    listener._executor = SimpleNamespace(submit=lambda fn, *args: fn(*args))
    listener._dedup = SimpleNamespace(es_duplicado=lambda _clave: False)
    listener._consumo = MagicMock()
    ctx = _ContextoDespachoMQTT(
        repo_disp=planta.dispositivos,
        repo_telem=planta.telemetria,
        disponibilidad_use_case=None,
        publicador=None,
        permitir_auto_registro=False,
    )
    listener._ejecutar_ingesta = lambda topico, payload: _despachar_mensaje_mqtt(topico, payload, ctx)
    return listener


@pytest.mark.parametrize("retenido", [True, False])
@pytest.mark.parametrize("prefijo", ["m/wifi", "pro15"])
def test_un_retenido_al_reiniciar_no_cuenta_como_recepcion(planta, prefijo, retenido):
    """Con el equipo caído, el backend reinicia y el broker le repite el último mensaje. En vivo sí cuenta."""
    ahora = datetime.now(timezone.utc)
    viejo = ahora - timedelta(hours=5)
    planta.trafo_1.visto_por_ultima_vez = planta.trafo_2.visto_por_ultima_vez = viejo
    minuto = (ahora - T0).total_seconds() / 60
    planta.monitor(minuto)
    assert len(planta.correo.mensajes) == 1

    ResolvedorDispositivoIngesta.limpiar_cache()  # reinicio
    MonitorearSaludDispositivosUseCase._cooldown_notificaciones.limpiar()
    fase = {"v": 220.0, "i": 10.0, "p": 2200.0, "pf": 0.98}
    if prefijo == "pro15":
        topico = f"pro15/{MAC}/inst/v1"
        payload = [{"id": medidor, "t": viejo.isoformat(), "f": [fase]} for medidor in (0, 1)]
    else:
        topico = f"m/wifi/{MAC}/inst"
        payload = {"timestamp": viejo.isoformat(), "phase_r": fase}
    mensaje = SimpleNamespace(topic=topico, payload=json.dumps(payload).encode(), retain=retenido)
    _listener(planta)._on_message(None, None, mensaje)

    volvio = planta.trafo_1.visto_por_ultima_vez > viejo
    assert volvio is not retenido
    if retenido:
        for m in (1, 60, 130, 260):
            planta.monitor(minuto + m)
        assert planta.trafo_1.estado == EstadoDispositivo.OFFLINE
        assert len(planta.correo.mensajes) == 1  # ni vuelta falsa ni segundo correo de corte
