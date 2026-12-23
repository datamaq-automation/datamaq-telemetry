"""tests/unit/test_reintento_aviso_corte.py — El correo de medidor sin comunicación se reintenta hasta que sale (#322)."""

import asyncio
import smtplib
import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.application.use_cases.gestionar_alertas import GestionarAlertasUseCase
from src.application.use_cases.monitorear_salud_dispositivos import MonitorearSaludDispositivosUseCase
from src.domain.telemetria.entities import AlertaDispositivo, Dispositivo
from src.domain.telemetria.value_objects import (
    EstadoAvisoCorte,
    EstadoDispositivo,
    MacAddress,
    ReglaAlertaConectividad,
    SeveridadAlerta,
)
from src.infrastructure.auth.email_service import SmtpEmailService
from src.infrastructure.fastapi import vigilancia_conectividad
from src.infrastructure.sqlalchemy.models import DeviceAlertModel
from src.infrastructure.sqlalchemy.repositories.avisos_corte_repository import MySQLAvisosCorteRepository
from tests.fakes.telemetria import FakeAvisosCorteRepo, FakeDispositivosRepo, FakeTelemetriaRepo
from tests.helpers.esquema import crear_esquema

T0 = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)  # 09:00 en Buenos Aires
MINUTO = timedelta(minutes=1)


class _ServidorSmtp:
    """Reemplaza a smtplib.SMTP. `caido` falla al conectar; `rechaza` falla al mandar a ese equipo."""

    def __init__(self) -> None:
        self.caido = False
        self.rechaza: str | None = None
        self.falla_al_cerrar = False
        self.al_mandar = lambda: None
        self.conexiones = 0
        self.correos: list[tuple[str, str]] = []

    def __call__(self, *_args, **_kwargs) -> "_ServidorSmtp":
        self.conexiones += 1
        if self.caido:
            raise ConnectionRefusedError("sin servidor")
        return self

    def __enter__(self) -> "_ServidorSmtp":
        return self

    def __exit__(self, *_exc) -> None:
        if self.falla_al_cerrar:
            raise TimeoutError("QUIT sin respuesta")

    def ehlo(self, _nombre: str) -> None: ...

    def send_message(self, msg) -> None:
        if self.rechaza and self.rechaza in msg["Subject"]:
            raise smtplib.SMTPDataError(550, b"rechazado")
        self.al_mandar()
        cuerpo = msg.get_body(preferencelist=("plain",)).get_content()
        self.correos.append((msg["Subject"], cuerpo))


class _Escenario:
    def __init__(self, smtp: _ServidorSmtp) -> None:
        self.smtp = smtp
        self.dispositivos = FakeDispositivosRepo()
        self.telemetria = FakeTelemetriaRepo()

    def equipo(self, id_: str = "upp", visto: datetime = T0) -> Dispositivo:
        dev = Dispositivo(
            id=id_,
            device_uid=MacAddress(f"AABBCCDDEE{len(self.dispositivos.dispositivos):02X}"),
            nombre=f"Medidor {id_}",
            estado=EstadoDispositivo.ONLINE,
            visto_por_ultima_vez=visto,
            esta_activo=True,
        )
        self.dispositivos.guardar(dev)
        return dev

    def alerta(self, resuelta: bool, aviso: EstadoAvisoCorte | None = None, id_: str = "upp") -> AlertaDispositivo:
        alerta = AlertaDispositivo(
            id=None,
            dispositivo_id=id_,
            tipo_alerta="PÉRDIDA_COMUNICACIÓN",
            severidad=SeveridadAlerta.CRITICAL,
            mensaje="Medidor sin comunicación desde las 09:00 del 21/12",
            esta_resuelta=resuelta,
            disparada_en=T0 + 20 * MINUTO,
            categoria="CONECTIVIDAD",
            aviso_correo=aviso,
        )
        self.telemetria.guardar_alerta(alerta)
        return alerta

    def vuelta_del_monitor(self, minutos: int) -> None:
        """Un monitor nuevo cada vez, como en producción: nada queda en la instancia."""
        MonitorearSaludDispositivosUseCase(
            self.dispositivos,
            self.telemetria,
            regla=ReglaAlertaConectividad(timeout_segundos=900),
            repo_avisos=FakeAvisosCorteRepo(self.telemetria),
        ).ejecutar(ahora=T0 + minutos * MINUTO)


def _activar_correo() -> None:
    servicio = SmtpEmailService(use_tls=False, app_env="production")
    MonitorearSaludDispositivosUseCase.configurar_notificador(servicio, ["dueno@example.com"])


@pytest.fixture
def esc():
    smtp = _ServidorSmtp()
    MonitorearSaludDispositivosUseCase._cooldown_notificaciones.limpiar()
    _activar_correo()
    with patch("src.infrastructure.auth.email_service.smtplib.SMTP", smtp):
        yield _Escenario(smtp)
    MonitorearSaludDispositivosUseCase.configurar_notificador(None, [])
    MonitorearSaludDispositivosUseCase._cooldown_notificaciones.limpiar()


def test_el_corte_se_reintenta_hasta_que_sale_y_no_se_repite_aunque_el_servicio_reinicie(esc):
    esc.equipo()
    esc.smtp.caido = True
    esc.vuelta_del_monitor(20)
    esc.vuelta_del_monitor(21)
    assert esc.smtp.correos == []

    MonitorearSaludDispositivosUseCase.configurar_notificador(None, [])  # reinicio: se pierde lo que está en memoria
    MonitorearSaludDispositivosUseCase._cooldown_notificaciones.limpiar()
    _activar_correo()
    esc.smtp.caido = False
    esc.vuelta_del_monitor(180)
    esc.vuelta_del_monitor(181)

    assert len(esc.smtp.correos) == 1
    asunto, cuerpo = esc.smtp.correos[0]
    assert "PÉRDIDA_COMUNICACIÓN" in asunto
    # La hora es la del corte y la de su detección, no la del envío (tres horas después).
    assert "desde las 09:00 del 21/12" in cuerpo
    assert "2026-12-21 12:20:00 UTC" in cuerpo


def test_la_vuelta_se_reintenta_hasta_que_sale(esc):
    dev = esc.equipo()
    esc.vuelta_del_monitor(20)
    dev.visto_por_ultima_vez = T0 + 75 * MINUTO
    esc.smtp.caido = True
    esc.vuelta_del_monitor(76)
    esc.smtp.caido = False
    esc.vuelta_del_monitor(77)
    esc.vuelta_del_monitor(78)

    asuntos = [asunto for asunto, _ in esc.smtp.correos]
    assert len(asuntos) == 2
    assert asuntos[1] == "[RESUELTA] Medidor volvió a transmitir — Medidor upp"
    assert "10:15 del 21/12" in esc.smtp.correos[1][1]


def test_si_vuelve_antes_de_que_salga_el_corte_va_un_solo_correo_con_las_dos_cosas(esc):
    dev = esc.equipo()
    esc.smtp.caido = True
    esc.vuelta_del_monitor(20)
    dev.visto_por_ultima_vez = T0 + 75 * MINUTO
    esc.vuelta_del_monitor(76)
    esc.smtp.caido = False
    esc.vuelta_del_monitor(77)
    esc.vuelta_del_monitor(78)

    assert len(esc.smtp.correos) == 1
    asunto, cuerpo = esc.smtp.correos[0]
    assert "estuvo sin comunicación y volvió a transmitir" in asunto
    assert "desde las 09:00 del 21/12" in cuerpo
    assert "a las 10:15 del 21/12" in cuerpo


def test_si_vuelve_mientras_sale_el_correo_de_corte_solo_falta_el_de_vuelta(esc):
    esc.equipo()

    def vuelve() -> None:
        esc.smtp.al_mandar = lambda: None
        alerta = esc.telemetria.alertas[0]
        MonitorearSaludDispositivosUseCase.marcar_recuperacion(alerta, T0 + 75 * MINUTO)

    esc.smtp.al_mandar = vuelve
    esc.vuelta_del_monitor(20)
    alerta = esc.telemetria.alertas[0]
    assert alerta.esta_resuelta  # guardar el resultado del envío no la reabre
    assert alerta.aviso_correo is EstadoAvisoCorte.VUELTA_PENDIENTE


def test_alerta_abierta_antes_de_esta_version_avisa_la_vuelta(esc):
    esc.equipo(visto=T0 + 75 * MINUTO)
    alerta = esc.alerta(resuelta=False)
    esc.vuelta_del_monitor(76)
    assert [asunto for asunto, _ in esc.smtp.correos] == ["[RESUELTA] Medidor volvió a transmitir — Medidor upp"]
    assert alerta.aviso_correo is EstadoAvisoCorte.COMPLETO


def test_alerta_ya_resuelta_antes_de_esta_version_no_manda_nada(esc):
    esc.equipo(visto=T0 + 75 * MINUTO)
    alerta = esc.alerta(resuelta=True)
    esc.vuelta_del_monitor(76)
    assert esc.smtp.correos == []
    assert alerta.aviso_correo is None


def test_sin_destinatarios_no_queda_nada_pendiente(esc):
    MonitorearSaludDispositivosUseCase.configurar_notificador(None, [])
    dev = esc.equipo()
    esc.vuelta_del_monitor(20)
    dev.visto_por_ultima_vez = T0 + 75 * MINUTO
    esc.vuelta_del_monitor(76)
    assert esc.telemetria.alertas[0].aviso_correo is None


def test_un_mensaje_rechazado_no_frena_a_los_demas(esc):
    esc.equipo("a")
    esc.equipo("b")
    esc.smtp.rechaza = "Medidor a"
    esc.vuelta_del_monitor(20)
    assert len(esc.smtp.correos) == 1
    assert "Medidor b" in esc.smtp.correos[0][0]


def test_sin_servidor_se_corta_la_vuelta_al_primer_intento(esc):
    for nombre in "abc":
        esc.equipo(nombre)
    esc.smtp.caido = True
    esc.vuelta_del_monitor(20)
    assert esc.smtp.conexiones == 1


def test_un_error_al_cerrar_la_conexion_no_repite_un_correo_ya_aceptado(esc):
    esc.equipo()
    esc.smtp.falla_al_cerrar = True
    esc.vuelta_del_monitor(20)
    esc.vuelta_del_monitor(21)
    assert len(esc.smtp.correos) == 1


def test_cerrar_la_alerta_a_mano_no_duplica_el_aviso_de_corte(esc):
    esc.equipo()
    esc.smtp.caido = True
    esc.vuelta_del_monitor(20)
    GestionarAlertasUseCase(esc.telemetria).resolver_alerta(1, observaciones="vista")
    esc.smtp.caido = False
    esc.vuelta_del_monitor(21)  # sigue sin transmitir: abre otra alerta
    esc.vuelta_del_monitor(22)
    assert len(esc.telemetria.alertas) == 2
    assert len(esc.smtp.correos) == 1


def test_repositorio_lista_lo_pendiente_y_cambia_el_estado_solo_si_no_cambio_antes():
    engine = create_engine("sqlite:///:memory:")
    crear_esquema(engine)
    filas = [
        (1, False, "corte_pendiente", 5),
        (2, True, "corte_pendiente", 1),  # cerrada a mano
        (3, True, "vuelta_pendiente", 3),
        (4, True, "corte_y_vuelta_pendiente", 2),
        (5, False, "corte_enviado", 0),
        (6, True, "completo", 0),
        (7, True, None, 0),
    ]
    with sessionmaker(bind=engine)() as db:
        for id_, resuelta, aviso, minuto in filas:
            db.add(
                DeviceAlertModel(
                    id=id_,
                    device_id="upp",
                    alert_type="PÉRDIDA_COMUNICACIÓN",
                    message="m",
                    is_resolved=resuelta,
                    triggered_at=T0 + minuto * MINUTO,
                    aviso_correo=aviso,
                )
            )
        db.commit()
        repo = MySQLAvisosCorteRepository(db)
        assert [a.id for a in repo.listar_pendientes()] == [4, 3, 1]
        assert repo.cambiar_estado(1, EstadoAvisoCorte.CORTE_PENDIENTE, EstadoAvisoCorte.CORTE_ENVIADO)
        assert not repo.cambiar_estado(1, EstadoAvisoCorte.CORTE_PENDIENTE, EstadoAvisoCorte.CORTE_ENVIADO)
        assert [a.id for a in repo.listar_pendientes()] == [4, 3]


def test_un_servidor_de_correo_colgado_no_bloquea_el_bucle_de_la_api():
    colgado, liberar = threading.Event(), threading.Event()

    def _vuelta_colgada(_settings) -> int:
        colgado.set()
        liberar.wait(5)
        return 0

    async def _escenario() -> bool:
        tarea = asyncio.create_task(vigilancia_conectividad.loop_vigilancia_conectividad())
        try:
            while not colgado.is_set():
                await asyncio.sleep(0.01)
            return not liberar.is_set()  # el bucle siguió atendiendo mientras el envío espera
        finally:
            liberar.set()
            tarea.cancel()
            await tarea

    with (
        patch.object(vigilancia_conectividad, "INTERVALO_VIGILANCIA_S", 0),
        patch.object(vigilancia_conectividad, "vigilar_conectividad_una_vez", side_effect=_vuelta_colgada),
    ):
        assert asyncio.run(asyncio.wait_for(_escenario(), timeout=4))
