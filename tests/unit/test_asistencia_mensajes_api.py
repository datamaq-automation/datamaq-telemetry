"""tests/unit/test_asistencia_mensajes_api.py — Conversación dentro de un caso, por HTTP (#325)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, select

from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.models import AuditLogModel
from src.infrastructure.sqlalchemy.models_asistencia import (
    CasoAsistenciaModel,
    ConversacionAsistenciaModel,
    LecturaAsistenciaModel,
    MensajeAsistenciaModel,
)
from src.infrastructure.sqlalchemy.repositories.asistencia_conversaciones_repository import (
    MySQLConversacionesAsistenciaRepository,
)
from tests.helpers.asistencia import AJENA, CASOS, Entorno, entorno_asistencia

SIN_LEER = "/api/v1/asistencia/sin-leer"
TEXTO = "Sigue sin marcar"


@pytest.fixture(scope="module")
def entorno() -> Iterator[Entorno]:
    with entorno_asistencia() as creado:
        yield creado


@pytest.fixture(autouse=True)
def _canal(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(get_settings(), "ASISTENCIA_CHATWOOT_URL", "https://crm.example")
    monkeypatch.setattr(get_settings(), "ASISTENCIA_CHATWOOT_INBOX", "identificador-de-prueba")
    monkeypatch.setattr(get_settings(), "ASISTENCIA_CHATWOOT_WEBHOOK_SECRET", "secreto-de-prueba")
    yield
    for modelo in (CasoAsistenciaModel, ConversacionAsistenciaModel, LecturaAsistenciaModel, MensajeAsistenciaModel):
        entorno.db.execute(delete(modelo))
    entorno.db.commit()


def _apagar(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "ASISTENCIA_CHATWOOT_INBOX", " ")


def _escribir(
    entorno: Entorno,
    caso_id: str,
    rol: str = "operador",
    texto: str = TEXTO,
    clave: str | None = None,
    **claims: Any,
) -> httpx.Response:
    cuerpo = {"texto": texto, "clave_envio": clave or str(uuid4())}
    return entorno.como(rol, **claims).post(f"{CASOS}/{caso_id}/mensajes", json=cuerpo)


def _conversacion(entorno: Entorno, caso_id: str) -> ConversacionAsistenciaModel:
    entorno.db.expire_all()
    consulta = select(ConversacionAsistenciaModel).where(ConversacionAsistenciaModel.caso_id == caso_id)
    return entorno.db.scalars(consulta).one()


def _responde_datamaq(
    entorno: Entorno,
    caso_id: str,
    texto: str = "Lo revisamos",
    hace_dias: int = 0,
    **campos: Any,
) -> str:
    ahora = datetime.now(timezone.utc).replace(microsecond=0)
    caso = entorno.db.get_one(CasoAsistenciaModel, caso_id)
    repo = MySQLConversacionesAsistenciaRepository(entorno.db)
    fila = MensajeAsistenciaModel(
        conversacion_id=repo.abrir_para_caso(caso_id, caso.usuario_id, ahora),
        autor=campos.pop("autor", "datamaq"),
        texto=texto,
        entrega="entregado",
        creado_en=ahora - timedelta(days=hace_dias),
        **campos,
    )
    entorno.db.add(fila)
    entorno.db.commit()
    return str(fila.id)


def test_conversacion_con_autores_en_orden_y_sin_identidades(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    res = _escribir(entorno, caso_id, texto="  Hola  ")
    assert res.status_code == 201, res.text
    _responde_datamaq(entorno, caso_id)
    _escribir(entorno, caso_id, "admin", "Soy otro")

    caso = entorno.como("operador").get(f"{CASOS}/{caso_id}").json()

    assert [(m["autor"], m["texto"], m["entrega"]) for m in caso["mensajes"]] == [
        ("yo", "Hola", "pendiente"),
        ("datamaq", "Lo revisamos", "entregado"),
        ("otra_persona", "Soy otro", "pendiente"),
    ]
    assert set(caso["mensajes"][0]) == {"id", "autor", "texto", "creado_en", "entrega", "opciones"}
    assert (caso["puede_escribir"], caso["origen"]) == (True, "formulario")


def test_el_asistente_se_distingue_y_no_cuenta_como_sin_leer(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    opciones = [{"titulo": "Sí", "valor": "si"}]
    _responde_datamaq(entorno, caso_id, "¿Es este?", autor="asistente", opciones_json=opciones)
    (mensaje,) = entorno.como("operador").get(f"{CASOS}/{caso_id}").json()["mensajes"]
    assert (mensaje["autor"], mensaje["opciones"]) == ("asistente", opciones)
    assert entorno.client.get(SIN_LEER).json() == {"casos": 0}


def test_repetir_la_clave_no_duplica_y_con_otro_texto_da_409(entorno: Entorno) -> None:
    caso_id, clave = entorno.abrir().json()["id"], str(uuid4())
    primero, segundo = (_escribir(entorno, caso_id, clave=clave) for _ in range(2))
    assert (primero.status_code, segundo.status_code) == (201, 200)
    assert primero.json() == segundo.json() and len(segundo.json()["mensajes"]) == 1
    otro = _escribir(entorno, caso_id, texto="Otra cosa", clave=clave)
    assert (otro.status_code, otro.json()["detail"]) == (409, "clave_envio_reutilizada")
    otro_caso = entorno.abrir().json()["id"]
    assert _escribir(entorno, otro_caso, clave=clave).status_code == 409


def test_envios_simultaneos_dejan_un_solo_mensaje(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> None:
    caso_id, clave = entorno.abrir().json()["id"], str(uuid4())
    _escribir(entorno, caso_id, clave=clave)
    real, llamadas = MySQLConversacionesAsistenciaRepository.obtener_por_clave, []

    def no_lo_ve_la_primera_vez(self: Any, *args: Any) -> Any:
        llamadas.append(args)
        return None if len(llamadas) == 1 else real(self, *args)

    monkeypatch.setattr(MySQLConversacionesAsistenciaRepository, "obtener_por_clave", no_lo_ve_la_primera_vez)
    res = _escribir(entorno, caso_id, clave=clave)
    assert (res.status_code, len(res.json()["mensajes"])) == (200, 1)


def test_escribir_en_un_caso_resuelto_lo_reabre_y_borra_la_fecha_de_cierre(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    entorno.como("superadmin").patch(f"{CASOS}/{caso_id}", json={"estado": "resuelto"})
    caso = entorno.db.get_one(CasoAsistenciaModel, caso_id)
    assert caso.resuelto_en == caso.actualizado_en

    assert _escribir(entorno, caso_id).json()["estado"] == "abierto"
    entorno.db.expire_all()
    assert entorno.db.get_one(CasoAsistenciaModel, caso_id).resuelto_en is None

    entorno.como("superadmin").patch(f"{CASOS}/{caso_id}", json={"estado": "en_curso"})
    assert _escribir(entorno, caso_id).json()["estado"] == "en_curso"


def test_una_conversacion_por_caso_a_nombre_de_quien_lo_abrio(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    _escribir(entorno, caso_id, "admin")
    _escribir(entorno, caso_id)
    conversacion = _conversacion(entorno, caso_id)
    assert conversacion.usuario_id == entorno.db.get_one(CasoAsistenciaModel, caso_id).usuario_id
    assert (conversacion.atiende, conversacion.en_curso_de) == ("persona", None)


def test_el_mensaje_queda_en_la_cola_sin_acelerar_los_reintentos(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    _escribir(entorno, caso_id)
    cola = _conversacion(entorno, caso_id)
    assert cola.proximo_intento_en is not None and cola.fallos == 0
    lejos = datetime(2099, 1, 1, tzinfo=timezone.utc)
    cola.proximo_intento_en, cola.fallos = lejos, 3
    entorno.db.commit()
    _escribir(entorno, caso_id)
    assert _conversacion(entorno, caso_id).proximo_intento_en == lejos


def test_sin_leer_es_por_usuario_y_nunca_retrocede(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    primera, segunda = _responde_datamaq(entorno, caso_id), _responde_datamaq(entorno, caso_id, "Otra más")

    def sin_leer(rol: str) -> tuple[int, int]:
        cliente = entorno.como(rol)
        return cliente.get(CASOS).json()[0]["respuestas_sin_leer"], cliente.get(SIN_LEER).json()["casos"]

    def leer(hasta: str) -> int:
        cuerpo = {"hasta_mensaje_id": hasta}
        return entorno.como("operador").post(f"{CASOS}/{caso_id}/leido", json=cuerpo).status_code

    assert sin_leer("operador") == (2, 1)
    assert leer(primera) == 204
    assert sin_leer("operador") == (1, 1)
    assert leer("999999999") == 204  # un id que no existe vale como el último del caso
    assert sin_leer("operador") == (0, 0)
    assert leer(primera) == 204
    assert sin_leer("operador") == (0, 0)
    assert sin_leer("admin") == (2, 1)
    assert sin_leer("superadmin") == (0, 0)
    assert int(segunda) > int(primera)


def test_contestar_marca_leido_lo_anterior_y_lo_viejo_no_cuenta(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    _responde_datamaq(entorno, caso_id, hace_dias=31)
    assert entorno.como("operador").get(SIN_LEER).json() == {"casos": 0}
    _responde_datamaq(entorno, caso_id)
    assert entorno.como("operador").get(SIN_LEER).json() == {"casos": 1}
    assert _escribir(entorno, caso_id).json()["respuestas_sin_leer"] == 0


def test_canal_apagado_se_lee_y_no_se_escribe(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> None:
    caso_id = entorno.abrir().json()["id"]
    _escribir(entorno, caso_id)
    _apagar(monkeypatch)
    res = _escribir(entorno, caso_id)
    assert (res.status_code, res.json()["detail"]) == (409, "canal_apagado")
    caso = entorno.client.get(f"{CASOS}/{caso_id}").json()
    assert (caso["puede_escribir"], len(caso["mensajes"])) == (False, 1)


def test_un_caso_ajeno_da_404_en_todas_las_rutas(entorno: Entorno) -> None:
    ajeno = entorno.abrir("superadmin", AJENA).json()["id"]
    _responde_datamaq(entorno, ajeno)
    for caso_id in (ajeno, "no-existe"):
        leido = entorno.como("operador").post(f"{CASOS}/{caso_id}/leido", json={"hasta_mensaje_id": "1"})
        for res in (_escribir(entorno, caso_id), leido):
            assert (res.status_code, res.json()["detail"]) == (404, "caso_no_encontrado")
    assert entorno.como("operador").get(SIN_LEER).json() == {"casos": 0}


def test_superadmin_y_sesiones_no_personales_no_escriben(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    assert _escribir(entorno, caso_id, "superadmin").status_code == 403
    assert _escribir(entorno, caso_id, tipo="pat").status_code == 403
    assert entorno.como("superadmin").get(f"{CASOS}/{caso_id}").json()["puede_escribir"] is False
    cuerpo = {"hasta_mensaje_id": "1"}
    assert entorno.client.post(f"{CASOS}/{caso_id}/leido", json=cuerpo).status_code == 204
    assert entorno.db.scalars(select(LecturaAsistenciaModel)).all() == []


def test_limite_de_mensajes_con_los_segundos_en_el_cuerpo(entorno: Entorno) -> None:
    caso_id, clave = entorno.abrir().json()["id"], str(uuid4())
    claves = (clave, *(str(uuid4()) for _ in range(19)))
    assert {_escribir(entorno, caso_id, clave=c).status_code for c in claves} == {201}
    res = _escribir(entorno, caso_id)
    assert (res.status_code, res.json()["detail"]) == (429, "limite_de_mensajes")
    assert 500 < res.json()["segundos"] <= 600
    assert res.headers["Retry-After"] == str(res.json()["segundos"])
    assert _escribir(entorno, caso_id, clave=clave).status_code == 200  # repetir no cuenta
    assert _escribir(entorno, caso_id, "admin").status_code == 201


def test_sin_sesion_401(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    entorno.app.dependency_overrides.pop(get_usuario_actual)
    cuerpo = {"texto": TEXTO, "clave_envio": str(uuid4())}
    leido = entorno.client.post(f"{CASOS}/{caso_id}/leido", json={"hasta_mensaje_id": "1"})
    escrito = entorno.client.post(f"{CASOS}/{caso_id}/mensajes", json=cuerpo)
    respuestas = (entorno.client.get(SIN_LEER), entorno.client.get(f"{CASOS}/{caso_id}"), leido, escrito)
    assert {r.status_code for r in respuestas} == {401}


@pytest.mark.parametrize("texto", ["   ", "x" * 2001])
def test_mensaje_invalido_422(entorno: Entorno, texto: str) -> None:
    assert _escribir(entorno, entorno.abrir().json()["id"], texto=texto).status_code == 422


def test_el_texto_no_va_a_la_auditoria_ni_a_los_logs(entorno: Entorno, capsys: pytest.CaptureFixture[str]) -> None:
    caso_id = entorno.abrir().json()["id"]
    _escribir(entorno, caso_id, texto="Llamar a Juana")
    entorno.db.expire_all()
    eventos = [e for e in entorno.db.scalars(select(AuditLogModel)) if e.recurso_id == caso_id]
    assert "ASISTENCIA_CASO_MENSAJE" in [e.accion for e in eventos]
    registro = capsys.readouterr()
    assert "Juana" not in registro.out + registro.err + "".join(str(e.metadatos) for e in eventos)
