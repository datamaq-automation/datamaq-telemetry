"""tests/unit/test_asistencia_correo_cliente.py — Correo a quien abrió el caso y no leyó la respuesta (#325)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from src.domain.asistencia.correo_cliente import APP_DE_PRODUCCION, PoliticaCorreoCliente
from src.domain.telemetria.value_objects import ResultadoEnvioCorreo
from src.infrastructure.auth.email_service import SmtpEmailService
from src.infrastructure.fastapi import asistencia_loop, auth_dependencies, dependencies_asistencia
from src.infrastructure.fastapi.asistencia_loop import avisar_respuestas
from src.infrastructure.settings.asistencia import AjustesAsistencia
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.models import UserModel
from src.infrastructure.sqlalchemy.models_asistencia import ConversacionAsistenciaModel, MensajeAsistenciaModel
from tests.helpers.asistencia import CASOS, ORG, PLANTA, Entorno, _Accesos, _Organizaciones, entorno_asistencia
from tests.helpers.asistencia_chatwoot import Banco, banco_asistencia

CLIENTE = "tecnico@cliente.example"


@pytest.fixture(scope="module")
def entorno() -> Iterator[Entorno]:
    with entorno_asistencia() as creado:
        yield creado


class Correos:
    def __init__(self, banco: Banco) -> None:
        self.banco, self.caso_id = banco, banco.abrir_caso()
        self.enviados: list[tuple[list[str], str, str, str]] = []
        self.resultado = ResultadoEnvioCorreo.ENVIADO
        banco.escribir(self.caso_id)

    def entregar(self, destinatarios: list[str], asunto: str, cuerpo: str, evento: str) -> ResultadoEnvioCorreo:
        self.enviados.append((destinatarios, asunto, cuerpo, evento))
        return self.resultado

    def responder(self, hace: timedelta = timedelta(minutes=3), autor: str = "datamaq") -> int:
        conversacion = self.banco.fila.id
        momento = datetime.now(timezone.utc) - hace
        fila = MensajeAsistenciaModel(
            conversacion_id=conversacion, autor=autor, texto="SECRETO", entrega="entregado", creado_en=momento
        )
        self.banco.db.add(fila)
        self.banco.db.commit()
        return fila.id

    def leer(self, hasta: int) -> None:
        cliente = self.banco.entorno.como("operador")
        res = cliente.post(f"{CASOS}/{self.caso_id}/leido", json={"hasta_mensaje_id": str(hasta)})
        assert res.status_code == 204

    def vuelta(self) -> int:
        """Cuántos correos salieron en una vuelta del bucle."""
        antes = len(self.enviados)
        avisar_respuestas(get_settings())
        return len(self.enviados) - antes


@pytest.fixture
def correos(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> Iterator[Correos]:
    monkeypatch.setattr(auth_dependencies, "repo_organizaciones_resuelto", _Organizaciones)
    monkeypatch.setattr(dependencies_asistencia, "get_accesos_planta_repository", lambda _: _Accesos())
    monkeypatch.setattr(asistencia_loop, "get_session_factory", dependencies_asistencia.get_session_factory)
    monkeypatch.setattr(get_settings(), "ASISTENCIA_CORREO_CLIENTE", "clientes")
    monkeypatch.setattr(get_settings(), "FRONTEND_URL", APP_DE_PRODUCCION)
    with banco_asistencia(entorno, monkeypatch) as banco:
        _usuario(banco, organization_id=ORG, role="operador", is_active=True, username=CLIENTE)
        creados = Correos(banco)
        monkeypatch.setattr(SmtpEmailService, "entregar_texto", lambda _, *datos: creados.entregar(*datos))
        yield creados


def _usuario(banco: Banco, **cambios: object) -> None:
    usuario = banco.db.get_one(UserModel, "usr-operador")
    for campo, valor in cambios.items():
        assert hasattr(usuario, campo)
        setattr(usuario, campo, valor)
    banco.db.commit()


def test_avisa_a_quien_abrio_con_el_enlace_y_sin_el_contenido(correos: Correos) -> None:
    correos.responder()

    assert correos.vuelta() == 1
    assert correos.enviados == [
        (
            [CLIENTE],
            "DataMaq respondió tu pedido de asistencia",
            f"Hola. Ya respondimos tu pedido de asistencia de la planta {PLANTA}.\n\n"
            f"Podés leer la respuesta y contestar acá: {APP_DE_PRODUCCION}/asistencia/casos/{correos.caso_id}\n\n"
            "No respondas a este correo: no nos llega a tu pedido.\n",
            "email_asistencia_respuesta",
        )
    ]


def test_uno_por_tanda_hasta_que_la_lea(correos: Correos) -> None:
    correos.responder()
    correos.responder()
    assert correos.vuelta() == 1

    ultimo = correos.responder()
    assert correos.vuelta() == 0

    correos.leer(ultimo)
    assert correos.vuelta() == 0

    correos.responder()
    assert correos.vuelta() == 1


@pytest.mark.parametrize("hace", [timedelta(seconds=90), timedelta(hours=25)])
def test_ni_antes_de_dos_minutos_ni_despues_de_un_dia(correos: Correos, hace: timedelta) -> None:
    correos.responder(hace)
    assert correos.vuelta() == 0


def test_los_dos_minutos_corren_desde_la_primera_respuesta(correos: Correos) -> None:
    correos.responder(timedelta(minutes=3))
    correos.responder(timedelta(seconds=5))
    assert correos.vuelta() == 1


def test_si_ya_la_leyo_no_avisa(correos: Correos) -> None:
    correos.leer(correos.responder())
    assert correos.vuelta() == 0


@pytest.mark.parametrize("autor", ["cliente", "asistente"])
def test_solo_avisa_de_lo_que_contesto_una_persona(correos: Correos, autor: str) -> None:
    correos.responder(autor=autor)
    assert correos.vuelta() == 0


@pytest.mark.parametrize(
    "cambio", [{"is_active": False}, {"organization_id": None}, {"role": "superadmin"}, {"username": "sin-correo"}]
)
def test_no_escribe_a_quien_ya_no_puede_ver_el_caso(correos: Correos, cambio: dict[str, object]) -> None:
    _usuario(correos.banco, **cambio)
    correos.responder()
    assert correos.vuelta() == 0


def test_no_escribe_a_quien_perdio_la_planta(correos: Correos, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_Organizaciones, "listar_plantas", lambda *_: [])
    correos.responder()
    assert correos.vuelta() == 0


def test_sin_servidor_de_correo_reintenta(correos: Correos) -> None:
    correos.responder()
    correos.resultado = ResultadoEnvioCorreo.SIN_SERVIDOR
    assert (correos.vuelta(), correos.vuelta()) == (1, 1)

    correos.resultado = ResultadoEnvioCorreo.ENVIADO
    assert (correos.vuelta(), correos.vuelta()) == (1, 0)


def test_un_mensaje_rechazado_no_se_repite(correos: Correos) -> None:
    correos.responder()
    correos.resultado = ResultadoEnvioCorreo.FALLIDO
    assert (correos.vuelta(), correos.vuelta()) == (1, 0)


def test_apagado_no_marca_nada(correos: Correos, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "ASISTENCIA_CORREO_CLIENTE", "apagado")
    correos.responder()
    assert correos.vuelta() == 0
    assert correos.banco.db.scalar(select(ConversacionAsistenciaModel.correo_mensaje_id)) is None


def test_un_error_no_corta_el_bucle(correos: Correos, monkeypatch: pytest.MonkeyPatch) -> None:
    def falla(*_: object) -> None:
        raise RuntimeError

    monkeypatch.setattr(asistencia_loop, "crear_avisar_respuestas", falla)
    assert correos.vuelta() == 0


STAGING = "https://app-staging.example"


@pytest.mark.parametrize(
    ("modo", "url", "direccion", "esperado"),
    [
        ("clientes", APP_DE_PRODUCCION, CLIENTE, True),
        ("clientes", STAGING, CLIENTE, False),
        ("clientes", STAGING, "Equipo@Datamaq.example", True),
        ("clientes", f"{APP_DE_PRODUCCION}.example", CLIENTE, False),
        ("internos", APP_DE_PRODUCCION, CLIENTE, False),
        ("internos", STAGING, "equipo@datamaq.example", True),
        ("apagado", APP_DE_PRODUCCION, "equipo@datamaq.example", False),
        ("si", APP_DE_PRODUCCION, CLIENTE, False),
        ("", APP_DE_PRODUCCION, CLIENTE, False),
    ],
)
def test_a_quien_se_puede_escribir(modo: str, url: str, direccion: str, esperado: bool) -> None:
    assert PoliticaCorreoCliente(modo, ["equipo@datamaq.example"], url).permite(direccion) is esperado


def test_por_defecto_esta_apagado() -> None:
    assert AjustesAsistencia.model_fields["ASISTENCIA_CORREO_CLIENTE"].default == "apagado"
