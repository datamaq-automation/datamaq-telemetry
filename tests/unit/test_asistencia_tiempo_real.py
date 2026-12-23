"""tests/unit/test_asistencia_tiempo_real.py — Webhook firmado de Chatwoot y aviso por `/ws/live` (#325)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest

from src.infrastructure.fastapi import asistencia_loop, server
from src.infrastructure.fastapi.asistencia_loop import Despertador, iniciar_asistencia, loop_asistencia
from src.infrastructure.fastapi.routes.asistencia_webhook_router import TAMANIO_MAXIMO
from src.infrastructure.fastapi.ws_live import ConnectedClient
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.repositories.asistencia_enlaces_repository import MySQLEnlacesAsistenciaRepository
from tests.fakes.chatwoot import AGENTE, ROBOT
from tests.helpers.asistencia import CASOS, ORG, OTRA_ORG, PLANTA, SIN_ASIGNAR, Entorno, entorno_asistencia
from tests.helpers.asistencia_chatwoot import AJUSTES, BASE, CONVERSACIONES, SECRETO, Banco, banco_asistencia

WEBHOOK = f"{BASE}/webhooks/chatwoot"


@pytest.fixture(scope="module")
def entorno() -> Iterator[Entorno]:
    with entorno_asistencia() as creado:
        yield creado


@pytest.fixture
def banco(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> Iterator[Banco]:
    with banco_asistencia(entorno, monkeypatch) as creado:
        yield creado
    server.active_websockets.clear()


def _enviar(banco: Banco, datos: Any, secreto: str = SECRETO, hace: float = 0) -> httpx.Response:
    cuerpo = datos if isinstance(datos, bytes) else json.dumps(datos).encode()
    momento = str(int(time.time() - hace))
    firma = hmac.new(secreto.encode(), f"{momento}.".encode() + cuerpo, hashlib.sha256).hexdigest()
    cabeceras = {"X-Chatwoot-Signature": f"sha256={firma}", "X-Chatwoot-Timestamp": momento}
    return banco.entorno.client.post(WEBHOOK, content=cuerpo, headers=cabeceras)


def _mensaje(numero: Any = 1, **cambios: Any) -> dict[str, Any]:
    base = {"event": "message_created", "id": 9, "message_type": "outgoing", "private": False, "sender": AGENTE}
    return {**base, "conversation": {"id": numero, "status": "open"}, **cambios}


def _con_caso(banco: Banco) -> str:
    caso_id = banco.abrir_caso()
    banco.vuelta()
    assert banco.fila.proximo_intento_en is None
    return caso_id


def test_la_respuesta_de_una_persona_llega_al_cliente(banco: Banco) -> None:
    caso_id = _con_caso(banco)
    banco.chatwoot.contesta_una_persona("Ya lo reviso")
    banco.chatwoot.pedidos.clear()
    res = _enviar(banco, _mensaje(content="Texto que no se usa"))
    assert (res.status_code, banco.chatwoot.pedidos) == (200, [])  # contesta sin esperar a Chatwoot
    for _ in range(2):  # un envío repetido no duplica
        _enviar(banco, _mensaje())
        banco.pasada()
    assert [m["texto"] for m in banco.caso(caso_id)["mensajes"]] == ["Ya lo reviso"]


@pytest.mark.parametrize(
    "datos",
    [
        _mensaje(private=True),
        _mensaje(sender=ROBOT),
        _mensaje(message_type="incoming", sender={"id": 1, "name": "Cliente app"}),
        _mensaje(message_type="activity", sender=None),
        _mensaje(numero=999),
        _mensaje(numero="1"),
        _mensaje(event="conversation_updated"),
        {"event": "conversation_typing_on", "conversation": {"id": 1}, "user": AGENTE},
        {"event": "conversation_status_changed", "id": 1, "status": "open"},
        ["lista"],
        b"no es json",
    ],
)
def test_lo_que_no_sirve_se_acepta_sin_releer(banco: Banco, datos: Any) -> None:
    """Incluye lo que escribe este servidor y los estados que cambió: no hay lecturas en cadena."""
    _con_caso(banco)
    assert _enviar(banco, datos).status_code == 200
    assert banco.fila.proximo_intento_en is None


def test_una_nota_interna_no_llega_al_cliente_aunque_se_relea(banco: Banco) -> None:
    caso_id = _con_caso(banco)
    banco.chatwoot.contesta_una_persona("Cliente difícil", private=True)
    _enviar(banco, _mensaje(private=True))
    banco.vuelta()
    assert banco.caso(caso_id)["mensajes"] == []


def test_resolver_en_chatwoot_llega_por_webhook(banco: Banco) -> None:
    caso_id = _con_caso(banco)
    banco.chatwoot.unica.estado = "resolved"
    _enviar(banco, {"event": "conversation_status_changed", "id": 1, "status": "resolved"})
    banco.pasada()
    assert banco.caso(caso_id)["estado"] == "resuelto"


@pytest.mark.parametrize(("secreto", "hace"), [("otro", 0), (SECRETO, 301), (SECRETO, -301)])
def test_firma_ajena_o_vieja_se_rechaza(banco: Banco, secreto: str, hace: float) -> None:
    _con_caso(banco)
    assert _enviar(banco, _mensaje(), secreto, hace).status_code == 401
    assert banco.fila.proximo_intento_en is None


@pytest.mark.parametrize("cabeceras", [{}, {"X-Chatwoot-Timestamp": "ayer", "X-Chatwoot-Signature": "sha256=x"}])
def test_sin_firma_se_rechaza(banco: Banco, cabeceras: dict[str, str]) -> None:
    assert banco.entorno.client.post(WEBHOOK, json=_mensaje(), headers=cabeceras).status_code == 401


def test_un_cuerpo_cambiado_invalida_la_firma(banco: Banco) -> None:
    firmado = _enviar(banco, _mensaje()).request
    cabeceras = {k: v for k, v in firmado.headers.items() if k.startswith("x-chatwoot")}
    assert banco.entorno.client.post(WEBHOOK, json=_mensaje(numero=2), headers=cabeceras).status_code == 401


def test_un_cuerpo_grande_se_corta_antes_de_la_firma(banco: Banco, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_llega(*_: Any) -> bool:
        raise AssertionError("calculó la firma")

    monkeypatch.setattr("src.infrastructure.fastapi.routes.asistencia_webhook_router.firma_valida", no_llega)
    partes = (b"x" * 65536 for _ in range(TAMANIO_MAXIMO // 65536 + 1))  # sin Content-Length
    assert banco.entorno.client.post(WEBHOOK, content=partes).status_code == 413


@pytest.mark.parametrize("falta", ["URL", "INBOX", "WEBHOOK_SECRET"])
def test_con_el_canal_apagado_no_existe(banco: Banco, monkeypatch: pytest.MonkeyPatch, falta: str) -> None:
    monkeypatch.setattr(get_settings(), f"ASISTENCIA_CHATWOOT_{falta}", " ")
    assert _enviar(banco, _mensaje()).status_code == 404
    assert iniciar_asistencia(get_settings()) is None


def test_abrir_la_conversacion_pide_releer_sin_esperar_a_chatwoot(banco: Banco) -> None:
    caso_id = _con_caso(banco)
    banco.chatwoot.falla["/"] = httpx.ConnectError("caído")
    banco.chatwoot.pedidos.clear()
    banco.caso(caso_id)
    assert banco.fila.proximo_intento_en is not None and banco.chatwoot.pedidos == []
    banco.chatwoot.falla.clear()
    banco.pasada()
    banco.caso(caso_id)  # enseguida, por el aviso: no vuelve a leer
    assert banco.fila.proximo_intento_en is None


def test_abrir_la_charla_con_el_asistente_tambien_pide_releer(banco: Banco) -> None:
    conversacion_id = banco.charlar()["id"]
    banco.vuelta()
    banco.entorno.client.get(f"{CONVERSACIONES}/{conversacion_id}")
    assert banco.fila.proximo_intento_en is not None


def test_con_fallos_previos_un_pedido_de_relectura_respeta_la_espera(banco: Banco) -> None:
    caso_id = _con_caso(banco)
    banco.chatwoot.falla["/"] = 500
    banco.vuelta()
    antes = banco.fila.proximo_intento_en
    _enviar(banco, _mensaje())
    banco.caso(caso_id)
    assert banco.fila.proximo_intento_en == antes


def test_un_webhook_durante_la_sincronizacion_no_se_pierde(banco: Banco, monkeypatch: pytest.MonkeyPatch) -> None:
    _con_caso(banco)
    leer = banco.canal.leer

    def leer_y_recibir(*datos: Any) -> Any:
        remota = leer(*datos)
        _enviar(banco, _mensaje())
        return remota

    monkeypatch.setattr(banco.canal, "leer", leer_y_recibir)
    banco.vuelta()
    assert banco.fila.proximo_intento_en is not None


def test_al_arrancar_se_releen_solo_las_no_resueltas(banco: Banco) -> None:
    repo = MySQLEnlacesAsistenciaRepository(banco.db)
    caso_id = _con_caso(banco)
    repo.pedir_relectura_de_no_resueltas(datetime.now(timezone.utc))
    assert banco.fila.proximo_intento_en is not None
    banco.entorno.como("superadmin").patch(f"{CASOS}/{caso_id}", json={"estado": "resuelto"})
    banco.vuelta()
    repo.pedir_relectura_de_no_resueltas(datetime.now(timezone.utc))
    assert banco.fila.proximo_intento_en is None


class _Socket:
    def __init__(self) -> None:
        self.recibido: list[dict[str, Any]] = []

    async def send_text(self, texto: str) -> None:
        self.recibido.append(json.loads(texto))


def _conectar(
    usuario: str, organizacion: str | None = ORG, plantas: frozenset[str] | None = frozenset({PLANTA}), **mas: Any
) -> Callable[[], list[dict[str, Any]]]:
    socket = _Socket()
    cliente = ConnectedClient(socket, organizacion, False, plantas, {"sub": usuario})  # type: ignore[arg-type]
    for campo, valor in mas.items():
        setattr(cliente, campo, valor)
    server.active_websockets.append(cliente)

    def recibido() -> list[dict[str, Any]]:
        assert server.async_loop is not None
        asyncio.run_coroutine_threadsafe(asyncio.sleep(0), server.async_loop).result(5)
        nuevos, socket.recibido = socket.recibido, []
        return nuevos

    return recibido


def _publico() -> dict[str, Callable[[], list[dict[str, Any]]]]:
    return {
        "autor": _conectar("usr-operador"),
        "misma_planta": _conectar("usr-otro"),
        "toda_la_organizacion": _conectar("usr-gerente", plantas=None),
        "otra_planta": _conectar("usr-lejos", plantas=frozenset({SIN_ASIGNAR})),
        "sin_plantas": _conectar("usr-nuevo", plantas=frozenset()),
        "otra_organizacion": _conectar("usr-ajeno", OTRA_ORG, None),
        "superadmin": _conectar("usr-superadmin", None, None, es_superadmin=True),
        "sin_sesion": _conectar("", None, None, claims=None),
    }


def test_con_caso_se_enteran_quienes_ven_la_planta(banco: Banco) -> None:
    caso_id = _con_caso(banco)
    publico = _publico()
    banco.chatwoot.contesta_una_persona("Secreto del cliente")
    banco.vuelta()
    recibido = {quien: leer() for quien, leer in publico.items()}
    assert {q for q, avisos in recibido.items() if avisos} == {
        "autor",
        "misma_planta",
        "toda_la_organizacion",
        "superadmin",
    }
    (aviso,) = recibido["autor"]
    assert set(aviso) == {"topic", "data", "received_at"}
    assert aviso["topic"] == "asistencia/conversacion"
    assert aviso["data"] == {"conversacion_id": banco.fila.id, "caso_id": caso_id}


def test_sin_caso_solo_se_entera_su_autor(banco: Banco) -> None:
    conversacion_id = banco.charlar()["id"]
    publico = _publico()
    banco.vuelta()
    recibido = {quien: leer() for quien, leer in publico.items()}
    assert [q for q, avisos in recibido.items() if avisos] == ["autor"]
    assert recibido["autor"][0]["data"] == {"conversacion_id": conversacion_id, "caso_id": None}


def test_si_no_cambio_nada_no_se_avisa(banco: Banco) -> None:
    caso_id = _con_caso(banco)
    leer = _conectar("usr-operador")
    banco.vuelta()
    assert leer() == []
    banco.entorno.como("superadmin").patch(f"{CASOS}/{caso_id}", json={"estado": "resuelto"})
    assert len(leer()) == 1


def test_el_bucle_relee_al_arrancar_y_lo_despierta_un_aviso(monkeypatch: pytest.MonkeyPatch) -> None:
    hechos: list[str] = []
    despertador = Despertador()

    class Canal:
        def cerrar(self) -> None:
            hechos.append("cerrar")

    async def correr() -> None:
        tarea = asyncio.create_task(loop_asistencia(get_settings(), Canal()))  # type: ignore[arg-type]
        for vueltas in (1, 2):
            async with asyncio.timeout(5):
                while hechos.count("vuelta") < vueltas:
                    await asyncio.sleep(0.01)
            despertador.despertar()
        await asistencia_loop.detener_asistencia(tarea)

    monkeypatch.setattr(asistencia_loop, "despertador", despertador)
    monkeypatch.setattr(asistencia_loop, "_pedir_relectura_inicial", lambda: hechos.append("inicial"))
    monkeypatch.setattr(asistencia_loop, "sincronizar_una_vez", lambda *_: hechos.append("vuelta") or True)
    asyncio.run(correr())
    assert hechos[:3] == ["inicial", "vuelta", "vuelta"]
    assert (hechos.count("inicial"), hechos[-1]) == (1, "cerrar")


def test_en_solo_lectura_no_hay_bucle(monkeypatch: pytest.MonkeyPatch) -> None:
    ajustes = get_settings().model_copy(
        update={"API_SOLO_LECTURA": True, **{f"ASISTENCIA_CHATWOOT_{k}": v for k, v in AJUSTES.items()}}
    )
    assert ajustes.asistencia_responde and iniciar_asistencia(ajustes) is None
