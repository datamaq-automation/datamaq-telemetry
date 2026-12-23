"""tests/unit/test_asistencia_conversaciones_api.py — Panel con asistente automático, por HTTP (#325)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, select

from src.domain.asistencia import textos_guion as textos
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.dependencies_asistencia import get_avisar_caso
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.models_asistencia import (
    CasoAsistenciaModel,
    ConversacionAsistenciaModel,
    LecturaAsistenciaModel,
    MensajeAsistenciaModel,
)
from src.infrastructure.sqlalchemy.repositories.asistencia_conversaciones_repository import (
    MySQLConversacionesAsistenciaRepository,
)
from tests.helpers.asistencia import AJENA, CASOS, PLANTA, SIN_ASIGNAR, Entorno, entorno_asistencia

INICIO = "/api/v1/asistencia/inicio"
CONVERSACIONES = "/api/v1/asistencia/conversaciones"
SIN_LEER = "/api/v1/asistencia/sin-leer"
CREDENCIALES = {
    "URL": "https://crm.example",
    "INBOX": "bandeja",
    "WEBHOOK_SECRET": "secreto-de-prueba",
    "CUENTA": "1",
    "BOT_TOKEN": "token-de-prueba",
}


@pytest.fixture(scope="module")
def entorno() -> Iterator[Entorno]:
    with entorno_asistencia() as creado:
        yield creado


@pytest.fixture(autouse=True)
def avisos(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Casos por los que salió el correo interno."""
    for nombre, valor in CREDENCIALES.items():
        monkeypatch.setattr(get_settings(), f"ASISTENCIA_CHATWOOT_{nombre}", valor)
    enviados: list[str] = []
    entorno.app.dependency_overrides[get_avisar_caso] = lambda: lambda caso_id, *_: enviados.append(caso_id)
    yield enviados
    entorno.app.dependency_overrides.pop(get_avisar_caso)
    for modelo in (CasoAsistenciaModel, ConversacionAsistenciaModel, LecturaAsistenciaModel, MensajeAsistenciaModel):
        entorno.db.execute(delete(modelo))
    entorno.db.commit()


def _decir(
    entorno: Entorno, conversacion: dict[str, Any] | None, dicho: str, rol: str = "operador", **mas: Any
) -> httpx.Response:
    """Elige la opción con ese título si está en el último mensaje; si no, lo escribe."""
    cliente = entorno.como(rol)
    opciones = conversacion["mensajes"][-1]["opciones"] if conversacion else cliente.get(INICIO).json()["opciones"]
    valor = next((o["valor"] for o in opciones if o["titulo"] == dicho), None)
    cuerpo = {"clave_envio": str(uuid4()), **({"valor": valor} if valor else {"texto": dicho}), **mas}
    ruta = f"{CONVERSACIONES}/{conversacion['id']}/mensajes" if conversacion else CONVERSACIONES
    return cliente.post(ruta, json=cuerpo)


def _charlar(entorno: Entorno, *dichos: str, rol: str = "operador") -> dict[str, Any]:
    conversacion: dict[str, Any] | None = None
    for dicho in dichos:
        res = _decir(entorno, conversacion, dicho, rol)
        assert res.status_code == 201, res.text
        conversacion = res.json()
    assert conversacion is not None
    return conversacion


def _fila(entorno: Entorno, conversacion_id: str) -> ConversacionAsistenciaModel:
    entorno.db.expire_all()
    return entorno.db.get_one(ConversacionAsistenciaModel, conversacion_id)


def test_inicio_saluda_y_no_guarda_nada(entorno: Entorno) -> None:
    inicio = entorno.como("operador").get(INICIO).json()
    assert (inicio["disponible"], inicio["texto"], inicio["conversacion"]) == (True, textos.SALUDO, None)
    assert [o["titulo"] for o in inicio["opciones"]] == [*textos.MOTIVOS.values(), textos.OPCION_PERSONA]
    assert entorno.db.scalars(select(ConversacionAsistenciaModel)).all() == []


@pytest.mark.parametrize("falta", CREDENCIALES)
def test_inicio_no_disponible_si_falta_una_variable(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch, falta: str
) -> None:
    monkeypatch.setattr(get_settings(), f"ASISTENCIA_CHATWOOT_{falta}", "")
    esperado = {"disponible": False, "texto": "", "opciones": [], "conversacion": None}
    assert entorno.como("operador").get(INICIO).json() == esperado
    res = entorno.client.post(CONVERSACIONES, json={"texto": "Hola", "clave_envio": str(uuid4())})
    assert (res.status_code, res.json()["detail"]) == (409, "canal_apagado")


def test_superadmin_y_sesiones_no_personales_no_tienen_panel(entorno: Entorno) -> None:
    for claims in ({"rol": "superadmin"}, {"rol": "operador", "tipo": "pat"}):
        cliente = entorno.como(**claims)
        assert cliente.get(INICIO).json()["disponible"] is False
        assert cliente.post(CONVERSACIONES, json={"texto": "Hola", "clave_envio": str(uuid4())}).status_code == 403


def test_sin_sesion_401(entorno: Entorno) -> None:
    entorno.app.dependency_overrides.pop(get_usuario_actual, None)
    cuerpo = {"texto": "Hola", "clave_envio": str(uuid4())}
    respuestas = [entorno.client.get(r) for r in (INICIO, f"{CONVERSACIONES}/x")]
    respuestas += [entorno.client.post(r, json=cuerpo) for r in (CONVERSACIONES, f"{CONVERSACIONES}/x/mensajes")]
    assert {r.status_code for r in respuestas} == {401}


def test_del_saludo_al_diagnostico_sin_caso_ni_correo(entorno: Entorno, avisos: list[str]) -> None:
    conversacion = _charlar(entorno, "No llegan datos")
    assert [(m["autor"], m["texto"]) for m in conversacion["mensajes"][:2]] == [
        ("asistente", textos.SALUDO),
        ("yo", "No llegan datos"),
    ]
    assert "Equipo 0: El equipo" in conversacion["mensajes"][2]["texto"]
    assert (conversacion["atiende"], conversacion["caso_id"]) == ("asistente", None)
    fin = _decir(entorno, conversacion, textos.OPCION_ME_ALCANZA).json()
    assert (fin["puede_escribir"], fin["mensajes"][-1]["texto"]) == (False, textos.CIERRE)
    assert entorno.client.get(CASOS).json() == [] and avisos == []
    assert _fila(entorno, fin["id"]).cerrada_en is not None
    assert entorno.client.get(INICIO).json()["conversacion"] is None
    tarde = _decir(entorno, fin, "Hola")
    assert (tarde.status_code, tarde.json()["detail"]) == (409, "conversacion_cerrada")


def test_el_pase_crea_el_caso_y_recien_ahi_avisa(entorno: Entorno, avisos: list[str]) -> None:
    conversacion = _charlar(entorno, "La bomba hace ruido", "No llegan datos", textos.OPCION_PERSONA)
    caso_id = conversacion["caso_id"]
    assert (conversacion["atiende"], conversacion["mensajes"][-1]["texto"]) == ("persona", textos.PASE)
    assert conversacion["mensajes"][-1]["opciones"] == []
    assert avisos == [caso_id]
    caso = entorno.client.get(f"{CASOS}/{caso_id}").json()
    assert (caso["origen"], caso["motivo"], caso["planta_id"]) == ("asistente", "sin_datos", PLANTA)
    assert (caso["descripcion"], caso["dispositivo_id"]) == ("La bomba hace ruido", f"equipo-{PLANTA}")
    assert caso["mensajes"] == conversacion["mensajes"]

    # Ya con una persona, el asistente calla y las dos rutas escriben en la misma conversación.
    sigue = _decir(entorno, conversacion, "Es urgente").json()
    assert (sigue["mensajes"][-1]["autor"], sigue["mensajes"][-1]["texto"]) == ("yo", "Es urgente")
    entorno.client.post(f"{CASOS}/{caso_id}/mensajes", json={"texto": "Sigue", "clave_envio": str(uuid4())})
    assert entorno.client.get(f"{CONVERSACIONES}/{conversacion['id']}").json()["mensajes"][-1]["texto"] == "Sigue"
    assert avisos == [caso_id]
    assert entorno.client.get(INICIO).json()["conversacion"] is None


def test_el_caso_incluye_toda_la_charla_en_orden(entorno: Entorno) -> None:
    """La app muestra el caso solo con `Caso.mensajes`, sin volver a pedir la conversación."""
    antes = _charlar(entorno, "La bomba hace ruido", "No llegan datos")
    caso_id = _decir(entorno, antes, textos.OPCION_PERSONA).json()["caso_id"]
    mensajes = entorno.client.get(f"{CASOS}/{caso_id}").json()["mensajes"]
    assert [m["id"] for m in mensajes[: len(antes["mensajes"])]] == [m["id"] for m in antes["mensajes"]]
    assert [m["texto"] for m in mensajes[len(antes["mensajes"]) :]] == [textos.OPCION_PERSONA, textos.PASE]
    ids = [int(m["id"]) for m in mensajes]
    assert ids == sorted(set(ids))
    assert [m["texto"] for m in mensajes if m["autor"] == "yo"] == [
        "La bomba hace ruido",
        "No llegan datos",
        textos.OPCION_PERSONA,
    ]


def test_un_caso_del_asistente_nunca_trae_sus_datos_en_null(entorno: Entorno) -> None:
    """Pasa directo a una persona, sin decir el motivo."""
    caso_id = _charlar(entorno, textos.OPCION_PERSONA)["caso_id"]
    caso = entorno.client.get(f"{CASOS}/{caso_id}").json()
    assert (caso["planta_id"], caso["motivo"]) == (PLANTA, "otro")
    assert isinstance(caso["planta_nombre"], str) and caso["planta_nombre"]
    assert isinstance(caso["diagnostico"]["hallazgos"], list)
    assert isinstance(caso["diagnostico"]["sugerencia"], str) and caso["diagnostico"]["evaluado_en"]
    esquema = entorno.app.openapi()["components"]["schemas"]["CasoDTO"]
    for campo in ("planta_id", "planta_nombre", "motivo", "diagnostico"):
        assert campo in esquema["required"] and "null" not in str(esquema["properties"][campo])


def test_una_opcion_elegida_tarde_deja_la_conversacion_igual(entorno: Entorno) -> None:
    conversacion = _charlar(entorno, textos.OPCION_PERSONA)
    cuerpo = {"valor": "listo", "clave_envio": str(uuid4())}
    res = entorno.client.post(f"{CONVERSACIONES}/{conversacion['id']}/mensajes", json=cuerpo)
    assert (res.status_code, res.json()) == (200, conversacion)


def test_valor_inventado_repite_la_pregunta_sin_mensaje_del_cliente(entorno: Entorno) -> None:
    conversacion = _charlar(entorno, "La bomba hace ruido")
    ruta = f"{CONVERSACIONES}/{conversacion['id']}/mensajes"
    cuerpo = {"valor": f"planta:{AJENA}", "clave_envio": str(uuid4())}
    res = entorno.client.post(ruta, json=cuerpo)
    nuevos = res.json()["mensajes"][len(conversacion["mensajes"]) :]
    assert res.status_code == 201
    assert [m["autor"] for m in nuevos] == ["asistente"]
    assert nuevos[0]["opciones"] == conversacion["mensajes"][-1]["opciones"]
    repetido = entorno.client.post(ruta, json=cuerpo)
    assert (repetido.status_code, repetido.json()) == (200, res.json())


def test_repetir_la_clave_no_duplica_ni_vuelve_a_contestar(entorno: Entorno) -> None:
    clave = str(uuid4())
    primero = _decir(entorno, None, "No llegan datos", clave_envio=clave)
    segundo = _decir(entorno, None, "No llegan datos", clave_envio=clave)
    assert (primero.status_code, segundo.status_code) == (201, 200)
    assert primero.json() == segundo.json()
    otro = _decir(entorno, None, "Tengo una alarma", clave_envio=clave)
    assert (otro.status_code, otro.json()["detail"]) == (409, "clave_envio_reutilizada")


def test_repetir_el_pase_no_crea_otro_caso(entorno: Entorno, avisos: list[str]) -> None:
    clave = str(uuid4())
    pases = [_decir(entorno, None, textos.OPCION_PERSONA, clave_envio=clave) for _ in range(2)]
    assert [p.status_code for p in pases] == [201, 200]
    assert len(entorno.client.get(CASOS).json()) == len(avisos) == 1


def test_una_sola_conversacion_sin_terminar_por_usuario(entorno: Entorno) -> None:
    conversacion = _charlar(entorno, "Una cosa")
    otra_pestania = entorno.client.post(CONVERSACIONES, json={"valor": "motivo:sin_datos", "clave_envio": str(uuid4())})
    assert (otra_pestania.status_code, otra_pestania.json()["id"]) == (201, conversacion["id"])
    previos, mensajes = conversacion["mensajes"], otra_pestania.json()["mensajes"]
    assert [m["id"] for m in mensajes[: len(previos)]] == [m["id"] for m in previos]
    agregado = mensajes[len(previos)]
    assert (agregado["autor"], agregado["texto"]) == ("yo", "No llegan datos")
    assert entorno.client.get(INICIO).json()["conversacion"] == otra_pestania.json()
    assert _charlar(entorno, "Otra", rol="admin")["id"] != conversacion["id"]


def test_abrir_a_la_vez_desde_dos_pestanias(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> None:
    conversacion = _charlar(entorno, "Una cosa")
    monkeypatch.setattr(MySQLConversacionesAsistenciaRepository, "en_curso", lambda *_: None)
    assert _decir(entorno, None, "No llegan datos").json()["id"] == conversacion["id"]


def test_abandonada_no_se_retoma_ni_deja_caso(entorno: Entorno, avisos: list[str]) -> None:
    vieja = _charlar(entorno, "Una cosa")
    fila = _fila(entorno, vieja["id"])
    fila.actualizada_en -= timedelta(hours=24)
    entorno.db.commit()
    assert entorno.client.get(INICIO).json()["conversacion"] is None
    assert _fila(entorno, vieja["id"]).cerrada_en is None  # el GET no escribe
    assert _charlar(entorno, "Otra")["id"] != vieja["id"]
    assert _fila(entorno, vieja["id"]).cerrada_en is not None
    assert entorno.client.get(CASOS).json() == [] and avisos == []


@pytest.mark.parametrize(
    "contexto",
    [
        {"planta_id": AJENA},
        {"dispositivo_id": f"equipo-{AJENA}"},
        {"planta_id": SIN_ASIGNAR, "dispositivo_id": f"equipo-{SIN_ASIGNAR}"},
        {"planta_id": "no-existe", "dispositivo_id": "no-existe"},
    ],
)
def test_un_contexto_sin_permiso_se_ignora_sin_revelar_nada(entorno: Entorno, contexto: dict[str, str]) -> None:
    con, clave = _decir(entorno, None, "Hola", contexto=contexto), str(uuid4())
    entorno.client.post(
        f"{CONVERSACIONES}/{con.json()['id']}/mensajes", json={"valor": "persona", "clave_envio": clave}
    )
    sin = _decir(entorno, None, "Hola")
    assert [m["texto"] for m in con.json()["mensajes"]] == [m["texto"] for m in sin.json()["mensajes"]]
    assert _fila(entorno, sin.json()["id"]).guion_json == _fila(entorno, con.json()["id"]).guion_json | {
        "planta_id": None,
        "pide_persona": False,
        "fallos": 1,
    }


def test_solo_la_ve_su_autor_hasta_que_hay_caso(entorno: Entorno) -> None:
    conversacion = _charlar(entorno, "Privado")
    ruta = f"{CONVERSACIONES}/{conversacion['id']}"
    for respuesta in (
        entorno.como("admin").get(ruta),
        _decir(entorno, conversacion, "Hola", rol="admin"),
        entorno.client.post(f"{ruta}/leido", json={"hasta_mensaje_id": "1"}),
        entorno.client.get(f"{CONVERSACIONES}/no-existe"),
    ):
        assert (respuesta.status_code, respuesta.json()["detail"]) == (404, "conversacion_no_encontrada")
    caso_id = _decir(entorno, conversacion, textos.OPCION_PERSONA).json()["caso_id"]
    autores = [m["autor"] for m in entorno.como("admin").get(f"{CASOS}/{caso_id}").json()["mensajes"]]
    assert "otra_persona" in autores and "yo" not in autores


def test_si_pierde_la_planta_deja_de_ver_la_conversacion_del_caso(entorno: Entorno) -> None:
    conversacion = _charlar(entorno, textos.OPCION_PERSONA)
    caso = entorno.db.get_one(CasoAsistenciaModel, conversacion["caso_id"])
    caso.planta_id = SIN_ASIGNAR
    entorno.db.commit()
    assert entorno.client.get(f"{CONVERSACIONES}/{conversacion['id']}").status_code == 404
    assert _decir(entorno, conversacion, "Hola").status_code == 404


def test_una_persona_que_interviene_antes_del_caso_calla_al_asistente(entorno: Entorno) -> None:
    conversacion = _charlar(entorno, "Una cosa")
    fila = _fila(entorno, conversacion["id"])
    fila.atiende = "persona"
    entorno.db.add(
        MensajeAsistenciaModel(
            conversacion_id=fila.id, autor="datamaq", texto="Hola", entrega="entregado", creado_en=fila.actualizada_en
        )
    )
    entorno.db.commit()
    assert entorno.como("operador").get(SIN_LEER).json() == {"casos": 1}
    actual = entorno.client.get(INICIO).json()["conversacion"]
    ultimo = actual["mensajes"][-1]["id"]
    ruta = f"{CONVERSACIONES}/{fila.id}/leido"
    assert entorno.client.post(ruta, json={"hasta_mensaje_id": ultimo}).status_code == 204
    assert entorno.client.get(SIN_LEER).json() == {"casos": 0}
    sigue = _decir(entorno, actual, "Gracias").json()
    assert (sigue["mensajes"][-1]["autor"], sigue["atiende"]) == ("yo", "persona")


def test_con_demasiados_pedidos_avisa_y_no_falla(entorno: Entorno, avisos: list[str]) -> None:
    for _ in range(5):
        entorno.abrir()
    avisos.clear()
    conversacion = _charlar(entorno, textos.OPCION_PERSONA)
    assert (conversacion["caso_id"], conversacion["mensajes"][-1]["texto"]) == (None, textos.LIMITE_DE_PEDIDOS)
    assert "WhatsApp" in textos.LIMITE_DE_PEDIDOS
    assert conversacion["mensajes"][-1]["opciones"][-1]["titulo"] == textos.OPCION_PERSONA
    assert avisos == []


def test_limite_de_mensajes(entorno: Entorno) -> None:
    conversacion = _charlar(entorno, "Una cosa")
    entorno.db.add_all(
        MensajeAsistenciaModel(
            conversacion_id=conversacion["id"],
            autor="cliente",
            usuario_id="usr-operador",
            clave_envio=str(uuid4()),
            texto="x",
            entrega="pendiente",
            creado_en=_fila(entorno, conversacion["id"]).actualizada_en,
        )
        for _ in range(19)
    )
    entorno.db.commit()
    for actual in (conversacion, None):
        res = _decir(entorno, actual, "Otra")
        assert (res.status_code, res.json()["detail"]) == (429, "limite_de_mensajes")


@pytest.mark.parametrize("cuerpo", [{}, {"texto": "Hola", "valor": "persona"}, {"texto": "  "}, {"valor": ""}])
def test_va_texto_o_valor_uno_solo(entorno: Entorno, cuerpo: dict[str, str]) -> None:
    res = entorno.como("operador").post(CONVERSACIONES, json={**cuerpo, "clave_envio": str(uuid4())})
    assert res.status_code == 422
