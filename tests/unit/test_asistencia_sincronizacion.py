"""tests/unit/test_asistencia_sincronizacion.py — Mensajes entre la app y Chatwoot, con uno simulado (#325)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete

from src.domain.asistencia import textos_guion as textos
from src.infrastructure.asistencia.chatwoot import SOLO_ARCHIVO
from src.infrastructure.sqlalchemy.models_asistencia import (
    ConversacionAsistenciaModel,
)
from src.infrastructure.sqlalchemy.repositories.asistencia_enlaces_repository import MySQLEnlacesAsistenciaRepository
from tests.fakes.chatwoot import BANDEJA, TOKEN
from tests.fakes.chatwoot import Conversacion as ConversacionFalsa
from tests.helpers.asistencia import CASOS, PLANTA, TEXTO, Entorno, entorno_asistencia
from tests.helpers.asistencia_chatwoot import BASE, CONVERSACIONES, SECRETO, Banco, banco_asistencia


@pytest.fixture(scope="module")
def entorno() -> Iterator[Entorno]:
    with entorno_asistencia() as creado:
        yield creado


@pytest.fixture
def banco(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> Iterator[Banco]:
    with banco_asistencia(entorno, monkeypatch) as creado:
        yield creado


def test_un_caso_del_formulario_llega_abierto_y_con_la_planta_primero(banco: Banco) -> None:
    caso_id = banco.abrir_caso()
    banco.escribir(caso_id)
    assert banco.vuelta()
    ficha, mensaje = banco.textos_remotos()
    assert ficha.startswith(f"Planta: {PLANTA}\nEquipo:") or ficha.startswith(f"Planta: {PLANTA}\nMotivo:")
    assert TEXTO in ficha and mensaje == "Hola"
    assert (banco.chatwoot.unica.estado, banco.chatwoot.unica.atributos) == ("open", {"planta": PLANTA})
    assert [m["entrega"] for m in banco.caso(caso_id)["mensajes"]] == ["entregado"]
    banco.vuelta()
    assert len(banco.textos_remotos()) == 2


def test_el_contacto_no_identifica_a_la_planta_ni_a_la_persona(banco: Banco) -> None:
    banco.abrir_caso()
    banco.vuelta()
    (contacto,) = banco.chatwoot.contactos.values()
    assert set(contacto) == {"source_id", "identifier", "name"}
    assert contacto["identifier"] == "app-dev:usuario:usr-operador"
    assert contacto["name"].startswith("Cliente app ") and PLANTA not in str(contacto)


def test_lo_que_contesta_una_persona_llega_una_vez_y_sin_formato(banco: Banco) -> None:
    caso_id = banco.abrir_caso()
    banco.vuelta()
    banco.chatwoot.contesta_una_persona("**Hola**, mirá [la guía](https://x.example/a_b)")
    banco.chatwoot.contesta_una_persona("Nota interna", private=True)
    banco.chatwoot.contesta_una_persona("Regla", content_attributes={"automation_rule_id": 3})
    banco.chatwoot.agregar(banco.chatwoot.unica, 3, "Plantilla")
    banco.chatwoot.contesta_una_persona("", attachments=[{"id": 1}])
    banco.vuelta()
    banco.vuelta()
    caso = banco.caso(caso_id)
    assert [(m["autor"], m["texto"]) for m in caso["mensajes"]] == [
        ("datamaq", "Hola, mirá la guía (https://x.example/a_b)"),
        ("datamaq", SOLO_ARCHIVO),
    ]
    assert caso["respuestas_sin_leer"] == 2


def test_un_mensaje_que_la_persona_elimina_deja_de_verse(banco: Banco) -> None:
    caso_id = banco.abrir_caso()
    banco.vuelta()
    mensaje = banco.chatwoot.contesta_una_persona("Me equivoqué")
    banco.vuelta()
    mensaje.update(content="Este mensaje fue eliminado", content_attributes={"deleted": True})
    banco.vuelta()
    assert banco.caso(caso_id)["mensajes"] == []


@pytest.mark.parametrize("vueltas_previas", [0, 1])
def test_si_se_pierde_la_confirmacion_el_mensaje_no_se_repite(banco: Banco, vueltas_previas: int) -> None:
    """Sin vueltas previas, lo que queda sin confirmar es la ficha del caso."""
    caso_id = banco.abrir_caso()
    for _ in range(vueltas_previas):
        banco.vuelta()
    banco.escribir(caso_id)
    banco.chatwoot.pierde_respuesta = True
    assert banco.vuelta() is False
    assert banco.vuelta() is True
    assert banco.textos_remotos()[1:] == ["Hola"]
    assert [m["entrega"] for m in banco.caso(caso_id)["mensajes"]] == ["entregado"]


def test_resolver_en_chatwoot_resuelve_el_caso_y_escribir_lo_reabre(banco: Banco) -> None:
    caso_id = banco.abrir_caso()
    banco.vuelta()
    banco.chatwoot.unica.estado = "resolved"
    banco.vuelta()
    assert banco.fila.proximo_intento_en is None
    assert banco.caso(caso_id)["estado"] == "resuelto"

    banco.escribir(caso_id, "Volvió a pasar")
    assert banco.caso(caso_id)["estado"] == "abierto"
    banco.vuelta()
    # Con el robot asignado, Chatwoot la reabre como `pending`: DataMaq no la vería.
    assert (banco.chatwoot.unica.estado, banco.caso(caso_id)["estado"]) == ("open", "abierto")
    banco.vuelta()
    assert banco.caso(caso_id)["estado"] == "abierto"

    banco.chatwoot.unica.estado = "resolved"
    banco.vuelta()
    assert banco.caso(caso_id)["estado"] == "resuelto"


def test_un_mensaje_sin_enviar_impide_dar_el_caso_por_resuelto(banco: Banco) -> None:
    caso_id = banco.abrir_caso()
    banco.vuelta()
    banco.escribir(caso_id, "Todavía no")
    banco.chatwoot.unica.estado = "resolved"
    banco.vuelta()
    assert (banco.caso(caso_id)["estado"], banco.chatwoot.unica.estado) == ("abierto", "open")


def test_resolver_en_la_app_no_toca_chatwoot(banco: Banco) -> None:
    caso_id = banco.abrir_caso()
    banco.vuelta()
    banco.entorno.como("superadmin").patch(f"{CASOS}/{caso_id}", json={"estado": "resuelto"})
    banco.vuelta()
    assert banco.chatwoot.unica.estado == "open"
    banco.escribir(caso_id)
    assert banco.fila.proximo_intento_en is not None


def test_la_charla_con_el_asistente_queda_pendiente_y_el_pase_la_abre(banco: Banco) -> None:
    conversacion = banco.charlar()
    banco.vuelta()
    remota = banco.chatwoot.unica
    assert remota.estado == "pending"
    assert [m["message_type"] for m in remota.mensajes] == [1, 0, 1]
    assert all(m["sender"]["type"] == "agent_bot" for m in remota.mensajes if m["message_type"] == 1)

    banco.charlar("persona", conversacion["id"])
    banco.vuelta()
    notas = [m["content"] for m in remota.mensajes if m["private"]]
    assert len(notas) == 1 and notas[0].startswith(f"Planta: {PLANTA}")
    assert (remota.estado, remota.atributos) == ("open", {"planta": PLANTA})
    banco.vuelta()
    assert len([m for m in remota.mensajes if m["private"]]) == 1
    assert "Planta:" not in str(banco.entorno.client.get(f"{CONVERSACIONES}/{conversacion['id']}").json())


def test_si_falla_el_cambio_a_abierta_se_reintenta(banco: Banco) -> None:
    banco.charlar("persona")
    banco.chatwoot.falla["toggle_status"] = 500
    assert banco.vuelta() is False
    assert banco.chatwoot.unica.estado == "pending"
    banco.chatwoot.falla.clear()
    enviados = len(banco.chatwoot.unica.mensajes)
    assert banco.vuelta() is True
    assert banco.chatwoot.unica.estado == "open"
    assert len(banco.chatwoot.unica.mensajes) == enviados


def test_una_persona_interviene_antes_del_pase(banco: Banco) -> None:
    conversacion = banco.charlar()
    banco.vuelta()
    banco.chatwoot.contesta_una_persona("Hola, soy Ana")
    banco.vuelta()
    actual = banco.entorno.como("operador").get(f"{CONVERSACIONES}/{conversacion['id']}").json()
    assert (actual["atiende"], actual["mensajes"][-1]["autor"]) == ("persona", "datamaq")
    assert banco.caso(actual["caso_id"])["origen"] == "asistente"
    assert banco.chatwoot.unica.estado == "open"


def test_si_interviene_sin_saber_la_planta_no_hay_caso(banco: Banco, monkeypatch: pytest.MonkeyPatch) -> None:
    conversacion = banco.charlar("motivo:otro")
    assert banco.fila.guion_json is not None and banco.fila.guion_json["planta_id"] is None
    banco.vuelta()
    banco.chatwoot.contesta_una_persona("¿De qué planta sos?")
    banco.vuelta()
    actual = banco.entorno.como("operador").get(f"{BASE}/inicio").json()["conversacion"]
    assert (actual["id"], actual["atiende"], actual["caso_id"]) == (conversacion["id"], "persona", None)
    assert banco.entorno.client.get(f"{BASE}/sin-leer").json() == {"casos": 1}
    banco.chatwoot.unica.estado = "resolved"
    banco.vuelta()
    assert banco.fila.cerrada_en is not None


@pytest.mark.parametrize("abandona", [True, False])
def test_lo_que_termina_sin_caso_se_resuelve_en_chatwoot(banco: Banco, abandona: bool) -> None:
    conversacion = banco.charlar()
    if abandona:
        banco.vuelta()
        fila = banco.fila
        fila.actualizada_en -= timedelta(hours=24)
        banco.db.commit()
    else:
        banco.charlar("listo", conversacion["id"])
    banco.vuelta()
    fila = banco.fila
    assert (banco.chatwoot.unica.estado, fila.proximo_intento_en, fila.en_curso_de) == ("resolved", None, None)
    assert fila.cerrada_en is not None and banco.entorno.client.get(CASOS).json() == []


@pytest.mark.parametrize("falla", [httpx.ConnectError("caído"), 500, 401, 429])
def test_canal_caido_corta_la_vuelta_y_espacia_los_intentos(banco: Banco, falla: int | Exception) -> None:
    banco.abrir_caso()
    banco.charlar()
    banco.chatwoot.falla["/"] = falla
    assert banco.vuelta() is False
    assert len(banco.chatwoot.pedidos) == 1  # no prueba con la otra
    banco.db.execute(delete(ConversacionAsistenciaModel).where(ConversacionAsistenciaModel.fallos == 0))
    banco.db.commit()
    esperas = []
    for _ in range(8):
        banco.vuelta()
        esperas.append(round(banco.minutos_hasta_la_proxima()))
    assert esperas == [2, 4, 8, 16, 32, 60, 60, 60]


def test_una_conversacion_rechazada_no_frena_a_las_demas(banco: Banco) -> None:
    banco.abrir_caso()
    banco.vuelta()
    mala = banco.fila.id
    banco.chatwoot.falla[mala] = 404
    banco.charlar()
    assert banco.vuelta() is True
    assert len(banco.chatwoot.conversaciones) == 2


def test_el_robot_solo_escribe_en_conversaciones_que_abrio_telemetry(banco: Banco) -> None:
    """El número sale de la respuesta de Chatwoot. Si el guardado no es de ese contacto, no se usa el token."""
    ajena = banco.chatwoot.conversaciones["prospecto"] = ConversacionFalsa(77, "prospecto")
    cuerpo = {"texto": "../conversations/77/messages", "clave_envio": str(uuid4())}
    assert banco.entorno.como("operador").post(CONVERSACIONES, json=cuerpo).status_code == 201
    banco.vuelta()
    assert ajena.mensajes == [] and banco.fila.chatwoot_conversacion_id != 77
    fila = banco.fila
    fila.chatwoot_conversacion_id = 77
    banco.db.commit()
    banco.chatwoot.pedidos.clear()
    banco.charlar("persona", fila.id)
    banco.vuelta()
    assert ajena.mensajes == [] and ajena.estado == "pending"
    assert not [p for p in banco.chatwoot.pedidos if "/accounts/" in p]


def test_sin_asistente_las_respuestas_siguen_andando(banco: Banco) -> None:
    banco.sin_asistente()
    caso_id = banco.abrir_caso()
    banco.escribir(caso_id)
    banco.vuelta()
    banco.chatwoot.contesta_una_persona("Hola")
    banco.vuelta()
    assert [m["autor"] for m in banco.caso(caso_id)["mensajes"]] == ["yo", "datamaq"]
    assert not [p for p in banco.chatwoot.pedidos if "/accounts/" in p]


def test_otro_proceso_no_repite_una_conversacion_tomada(banco: Banco, monkeypatch: pytest.MonkeyPatch) -> None:
    banco.abrir_caso()
    monkeypatch.setattr(MySQLEnlacesAsistenciaRepository, "reclamar", lambda *_: False)
    assert banco.vuelta() is True
    assert banco.chatwoot.pedidos == []


def test_ni_textos_ni_credenciales_en_los_logs(banco: Banco, capsys: pytest.CaptureFixture[str], caplog: Any) -> None:
    caplog.set_level("INFO")
    caso_id = banco.abrir_caso()
    banco.escribir(caso_id, "Llamar a Juana")
    banco.vuelta()
    banco.chatwoot.falla["/"] = 500
    banco.vuelta()
    salida = capsys.readouterr()
    registro = salida.out + salida.err + caplog.text
    assert "asistencia_sincronizacion_fallida" in registro
    for secreto in ("Juana", BANDEJA, TOKEN, SECRETO, textos.SALUDO):
        assert secreto not in registro
