"""tests/integration/test_asistencia_api.py — Asistencia técnica por HTTP, con repositorios reales sobre SQLite (#321)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.auth.entities import AccesoPlantaUsuario
from src.domain.telemetria.entities import Planta
from src.infrastructure.fastapi import server
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case, get_usuarios_repository
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.dependencies_asistencia import get_avisar_caso
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import Base, get_db_session
from src.infrastructure.sqlalchemy.models import (
    AuditLogModel,
    DeviceAlertModel,
    DeviceModel,
    FacilityModel,
    OrganizationModel,
    UserModel,
)
from src.infrastructure.sqlalchemy.models_asistencia import CasoAsistenciaModel
from src.infrastructure.sqlalchemy.repositories.asistencia_casos_repository import MySQLCasosAsistenciaRepository
from tests.helpers.esquema import crear_esquema

ORG, OTRA_ORG = "org-prueba", "org-ajena"
PLANTA, SIN_ASIGNAR, AJENA = "planta-prueba", "planta-sin-asignar", "planta-ajena"
PLANTAS = ((PLANTA, ORG), (SIN_ASIGNAR, ORG), (AJENA, OTRA_ORG))
RUTA = "/api/v1/asistencia/diagnosticos"
CASOS = "/api/v1/asistencia/casos"
TEXTO = "El tablero marca 0 desde ayer"


class _Organizaciones:
    def listar_plantas(self, organizacion_id: str | None = None) -> list[Planta]:
        return [Planta(id=p, organizacion_id=o, nombre=p) for p, o in PLANTAS if organizacion_id in (None, o)]

    def obtener_planta_por_id(self, planta_id: str) -> Planta | None:
        return next((p for p in self.listar_plantas() if p.id == planta_id), None)


class _Accesos:
    def listar_por_usuario(self, usuario_id: str) -> list[AccesoPlantaUsuario]:
        return [AccesoPlantaUsuario(usuario_id, PLANTA)]


@dataclass
class Entorno:
    app: FastAPI
    client: TestClient
    db: Session

    def como(self, rol: str, **claims: Any) -> TestClient:
        org = None if rol == "superadmin" else ORG
        identidad = {"sub": f"usr-{rol}", "rol": rol, "org": org, **claims}
        self.app.dependency_overrides[get_usuario_actual] = lambda: identidad
        return self.client

    def pedir(self, cuerpo: dict[str, Any], rol: str = "operador") -> httpx.Response:
        return self.como(rol).post(RUTA, json=cuerpo)

    def abrir(self, rol: str = "operador", planta_id: str = PLANTA, **cambios: Any) -> httpx.Response:
        cuerpo = {"planta_id": planta_id, "motivo": "sin_datos", "descripcion": TEXTO, "clave_envio": str(uuid4())}
        return self.como(rol).post(CASOS, json={**cuerpo, **cambios})


@pytest.fixture(scope="module")
def monkeypatch_modulo() -> Iterator[pytest.MonkeyPatch]:
    with pytest.MonkeyPatch.context() as parche:
        yield parche


@pytest.fixture(scope="module")
def entorno(monkeypatch_modulo: pytest.MonkeyPatch) -> Iterator[Entorno]:
    """Una sola app por módulo: crearla es lo lento, y las pruebas no dependen de su orden."""
    monkeypatch = monkeypatch_modulo
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("API_SECRET_KEY", "clave-de-prueba-solo-para-asistencia-0123456789")
    monkeypatch.setenv("TOPOLOGIA_BACKEND", "mysql")
    get_settings.cache_clear()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    fabrica = sessionmaker(autoflush=False, bind=engine)
    db = fabrica()
    db.add_all([OrganizationModel(id=o, nombre=o) for o in (ORG, OTRA_ORG)])
    db.flush()
    db.add_all([FacilityModel(id=p, organization_id=o, name=p) for p, o in PLANTAS])
    db.flush()
    ahora = datetime.now(timezone.utc)
    for n, (planta_id, _) in enumerate(PLANTAS):
        db.add(
            DeviceModel(
                id=f"equipo-{planta_id}",
                facility_id=planta_id,
                device_uid=f"AA:BB:CC:DD:EE:0{n}",
                name=f"Equipo {n}",
                estado="ONLINE",
                last_seen_at=ahora - timedelta(hours=2),
            )
        )
    db.add(UserModel(id="usr-operador", username="tecnico@cliente.example", password_hash="x", role="operador"))
    db.commit()
    organizaciones = _Organizaciones()
    monkeypatch.setattr(
        "src.infrastructure.fastapi.planta_ownership.repo_organizaciones_resuelto", lambda *_, **__: organizaciones
    )
    monkeypatch.setattr("src.infrastructure.fastapi.auditoria_superadmin.get_session_factory", lambda: fabrica)
    monkeypatch.setattr("src.infrastructure.fastapi.dependencies_asistencia.get_session_factory", lambda: fabrica)
    app = server.create_app()
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_acceso_plantas_use_case] = lambda: GestionarAccesoPlantasUseCase(
        _Accesos(),  # type: ignore[arg-type]
        organizaciones,  # type: ignore[arg-type]
        get_usuarios_repository(db),
    )
    with TestClient(app) as client:
        yield Entorno(app, client, db)
    get_settings.cache_clear()
    db.close()
    engine.dispose()


def _filas(db: Session) -> dict[str, int]:
    return {t.name: db.scalar(select(func.count()).select_from(t)) or 0 for t in Base.metadata.sorted_tables}


def test_diagnostico_de_la_planta_con_la_hora_del_dato_y_sin_guardar_nada(entorno: Entorno) -> None:
    antes = _filas(entorno.db)
    res = entorno.pedir({"planta_id": PLANTA, "motivo": "sin_datos"})
    assert res.status_code == 200, res.text
    datos = res.json()
    (hallazgo,) = datos["hallazgos"]
    # ONLINE en la base con un dato de hace dos horas: no puede ser `ok`.
    assert (hallazgo["codigo"], hallazgo["nivel"]) == ("equipo_dato_atrasado", "atencion")
    assert (hallazgo["dispositivo_id"], hallazgo["dispositivo_nombre"]) == (f"equipo-{PLANTA}", "Equipo 0")
    assert hallazgo["medido_en"].endswith("Z") and datos["evaluado_en"].endswith("Z")
    assert datos["sugerencia"]
    assert _filas(entorno.db) == antes


def test_alarma_solo_trae_las_abiertas_de_la_planta(entorno: Entorno) -> None:
    casos = ((PLANTA, "Propia", False), (PLANTA, "Vieja", True), (SIN_ASIGNAR, "Otra", False))
    for n, (planta_id, mensaje, resuelta) in enumerate(casos, start=1):
        entorno.db.add(
            DeviceAlertModel(
                id=n,
                device_id=f"equipo-{planta_id}",
                alert_type=mensaje,
                severity="CRITICAL",
                message=mensaje,
                is_resolved=resuelta,
            )
        )
    entorno.db.commit()
    res = entorno.pedir({"planta_id": PLANTA, "motivo": "alarma"})
    alarmas = [h["texto"] for h in res.json()["hallazgos"] if h["codigo"] == "alarma_abierta"]
    assert alarmas == ["Alarma abierta: Propia."]


@pytest.mark.parametrize("rol", ["operador", "admin"])
@pytest.mark.parametrize("planta_id", [SIN_ASIGNAR, AJENA, "inexistente"])
def test_planta_no_permitida_404_igual_en_los_tres_casos(entorno: Entorno, rol: str, planta_id: str) -> None:
    res = entorno.pedir({"planta_id": planta_id, "motivo": "sin_datos"}, rol)
    assert (res.status_code, res.json()["detail"]) == (404, "planta_no_encontrada")


@pytest.mark.parametrize("motivo", ["sin_datos", "otro"])
@pytest.mark.parametrize("equipo", [f"equipo-{SIN_ASIGNAR}", f"equipo-{AJENA}", "inexistente"])
def test_equipo_de_otra_planta_404(entorno: Entorno, equipo: str, motivo: str) -> None:
    res = entorno.pedir({"planta_id": PLANTA, "motivo": motivo, "dispositivo_id": equipo})
    assert (res.status_code, res.json()["detail"]) == (404, "dispositivo_no_encontrado")


def test_superadmin_diagnostica_cualquier_planta(entorno: Entorno) -> None:
    res = entorno.pedir({"planta_id": AJENA, "motivo": "medicion_dudosa"}, "superadmin")
    assert [h["codigo"] for h in res.json()["hallazgos"]] == ["equipo_dato_atrasado", "lectura_sin_valores"]


def test_motivo_desconocido_422_y_sin_sesion_401(entorno: Entorno) -> None:
    assert entorno.pedir({"planta_id": PLANTA, "motivo": "xx"}).status_code == 422
    entorno.app.dependency_overrides.pop(get_usuario_actual)
    assert entorno.client.post(RUTA, json={"planta_id": PLANTA, "motivo": "otro"}).status_code == 401


# --- Casos ---


@pytest.fixture(autouse=True)
def _sin_casos(entorno: Entorno) -> Iterator[None]:
    yield
    entorno.db.execute(delete(CasoAsistenciaModel))
    entorno.db.commit()


def _casos_guardados(db: Session) -> list[CasoAsistenciaModel]:
    db.expire_all()
    return list(db.scalars(select(CasoAsistenciaModel)))


def test_alta_guarda_el_diagnostico_del_servidor_y_no_el_del_navegador(entorno: Entorno) -> None:
    res = entorno.abrir(dispositivo_id=f"equipo-{PLANTA}", diagnostico={"hallazgos": []}, estado="resuelto")
    assert res.status_code == 201, res.text
    caso = res.json()
    assert [h["codigo"] for h in caso["diagnostico"]["hallazgos"]] == ["equipo_dato_atrasado"]
    assert (caso["estado"], caso["descripcion"], caso["creado_por_mi"]) == ("abierto", TEXTO, True)
    assert (caso["planta_nombre"], caso["dispositivo_nombre"]) == (PLANTA, "Equipo 0")
    assert caso["creado_por"] is None
    assert entorno.client.get(f"{CASOS}/{caso['id']}").json() == caso
    (resumen,) = entorno.client.get(CASOS).json()
    assert resumen == {k: v for k, v in caso.items() if k not in ("descripcion", "diagnostico", "creado_por")}


def test_doble_envio_devuelve_el_mismo_caso_y_avisa_una_vez(entorno: Entorno) -> None:
    avisos: list[str] = []
    entorno.app.dependency_overrides[get_avisar_caso] = lambda: lambda caso_id, *_: avisos.append(caso_id)
    try:
        clave = str(uuid4())
        primero, segundo = entorno.abrir(clave_envio=clave), entorno.abrir(clave_envio=clave)
    finally:
        entorno.app.dependency_overrides.pop(get_avisar_caso)
    assert (primero.status_code, segundo.status_code) == (201, 200)
    assert primero.json() == segundo.json()
    assert avisos == [primero.json()["id"]]


def test_envios_simultaneos_con_la_misma_clave_dejan_un_solo_caso(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    clave = str(uuid4())
    primero = entorno.abrir(clave_envio=clave)
    real, llamadas = MySQLCasosAsistenciaRepository.obtener_por_clave, []

    def no_lo_ve_la_primera_vez(self: Any, *args: Any) -> Any:
        llamadas.append(args)
        return None if len(llamadas) == 1 else real(self, *args)

    monkeypatch.setattr(MySQLCasosAsistenciaRepository, "obtener_por_clave", no_lo_ve_la_primera_vez)
    segundo = entorno.abrir(clave_envio=clave)
    assert (segundo.status_code, segundo.json()["id"]) == (200, primero.json()["id"])
    assert len(_casos_guardados(entorno.db)) == 1


def test_misma_clave_con_otros_datos_409_y_de_otro_usuario_es_otro_caso(entorno: Entorno) -> None:
    clave = str(uuid4())
    assert entorno.abrir(clave_envio=clave).status_code == 201
    res = entorno.abrir(clave_envio=clave, descripcion="Otra cosa")
    assert (res.status_code, res.json()["detail"]) == (409, "clave_envio_reutilizada")
    assert entorno.abrir("admin", clave_envio=clave).status_code == 201


def test_limite_de_altas_por_usuario(entorno: Entorno) -> None:
    clave = str(uuid4())
    assert [entorno.abrir(clave_envio=c).status_code for c in (clave, *(str(uuid4()) for _ in range(4)))] == [201] * 5
    res = entorno.abrir()
    assert (res.status_code, res.json()["detail"]) == (429, "limite_de_casos")
    assert 3500 < int(res.headers["Retry-After"]) <= 3600
    assert entorno.abrir(clave_envio=clave).status_code == 200  # repetir un envío no cuenta
    assert entorno.abrir("admin").status_code == 201


@pytest.mark.parametrize("identidad", [{"client_id": "cliente-oauth"}, {"tipo": "pat"}])
def test_alta_exige_sesion_propia(entorno: Entorno, identidad: dict[str, Any]) -> None:
    cuerpo = {"planta_id": PLANTA, "motivo": "otro", "descripcion": TEXTO, "clave_envio": str(uuid4())}
    res = entorno.como("operador", **identidad).post(CASOS, json=cuerpo)
    assert (res.status_code, res.json()["detail"]) == (403, "forbidden")


@pytest.mark.parametrize(
    "cambio", [{"descripcion": "   "}, {"descripcion": "x" * 2001}, {"clave_envio": "x"}, {"motivo": "x"}]
)
def test_alta_invalida_422(entorno: Entorno, cambio: dict[str, Any]) -> None:
    assert entorno.abrir(**cambio).status_code == 422
    assert _casos_guardados(entorno.db) == []


@pytest.mark.parametrize("planta_id", [SIN_ASIGNAR, AJENA, "inexistente"])
def test_casos_de_otra_planta_no_se_abren_ni_se_ven(entorno: Entorno, planta_id: str) -> None:
    res = entorno.abrir(planta_id=planta_id)
    assert (res.status_code, res.json()["detail"]) == (404, "planta_no_encontrada")
    assert entorno.client.get(CASOS, params={"planta_id": planta_id}).status_code == 404
    if planta_id == "inexistente":
        return
    ajeno = entorno.abrir("superadmin", planta_id).json()["id"]
    for rol in ("operador", "admin"):
        cliente = entorno.como(rol)
        assert cliente.get(CASOS).json() == []
        res = cliente.get(f"{CASOS}/{ajeno}")
        assert (res.status_code, res.json()["detail"]) == (404, "caso_no_encontrado")


def test_equipo_de_otra_planta_no_abre_caso(entorno: Entorno) -> None:
    assert entorno.abrir(dispositivo_id=f"equipo-{SIN_ASIGNAR}").json()["detail"] == "dispositivo_no_encontrado"
    assert _casos_guardados(entorno.db) == []


def test_admin_de_la_planta_ve_el_caso_del_operador_sin_su_correo(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    caso = entorno.como("admin").get(f"{CASOS}/{caso_id}").json()
    assert (caso["creado_por_mi"], caso["creado_por"]) == (False, None)


def test_superadmin_ve_todo_filtra_cambia_el_estado_y_queda_auditado(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    entorno.abrir("superadmin", AJENA)
    cliente = entorno.como("superadmin")
    assert len(cliente.get(CASOS).json()) == 2
    assert len(cliente.get(CASOS, params={"limite": 1}).json()) == 1
    assert [c["id"] for c in cliente.get(CASOS, params={"planta_id": PLANTA}).json()] == [caso_id]
    for estado in ("en_curso", "resuelto", "abierto", "abierto"):
        res = cliente.patch(f"{CASOS}/{caso_id}", json={"estado": estado})
        assert (res.status_code, res.json()["estado"]) == (200, estado)
    assert res.json()["creado_por"] == "tecnico@cliente.example"
    assert cliente.get(CASOS, params={"estado": "resuelto"}).json() == []
    entorno.db.expire_all()
    eventos = [e for e in entorno.db.scalars(select(AuditLogModel)) if e.recurso_id == caso_id]
    acciones = [e.accion for e in eventos]
    assert acciones.count("ASISTENCIA_CASO_CREADO") == 1
    assert acciones.count("ASISTENCIA_CASO_ESTADO") == 3  # repetir el mismo estado no registra nada
    assert "LECTURA_SUPERADMIN_ORGANIZACION" in acciones
    assert all(TEXTO not in str(e.metadatos) for e in eventos)


def test_cambiar_estado_es_solo_del_superadmin(entorno: Entorno) -> None:
    caso_id = entorno.abrir().json()["id"]
    for rol in ("operador", "admin"):
        assert entorno.como(rol).patch(f"{CASOS}/{caso_id}", json={"estado": "resuelto"}).status_code == 403
    res = entorno.como("superadmin").patch(f"{CASOS}/no-existe", json={"estado": "resuelto"})
    assert (res.status_code, res.json()["detail"]) == (404, "caso_no_encontrado")


@pytest.mark.parametrize(
    ("destino", "falla", "esperado"),
    [("", False, "sin_configurar"), ("a@x.example, b@x.example", False, "enviado"), ("a@x.example", True, "fallido")],
)
def test_aviso_sin_mediciones_y_el_caso_queda_aunque_falle(
    entorno: Entorno,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    destino: str,
    falla: bool,
    esperado: str,
) -> None:
    enviados: list[EmailMessage] = []

    @contextmanager
    def smtp_falso(*_: Any, **__: Any) -> Iterator[SimpleNamespace]:
        if falla:
            raise ConnectionRefusedError("sin servidor")
        yield SimpleNamespace(ehlo=lambda *_: None, starttls=lambda: None, send_message=enviados.append)

    monkeypatch.setattr("src.infrastructure.auth.email_service.smtplib.SMTP", smtp_falso)
    ajustes = get_settings().model_copy(update={"ASISTENCIA_EMAIL_DESTINATARIOS": destino, "APP_ENV": "development"})
    entorno.app.dependency_overrides[get_avisar_caso] = lambda: get_avisar_caso(ajustes)
    try:
        res = entorno.abrir(motivo="medicion_dudosa")
    finally:
        entorno.app.dependency_overrides.pop(get_avisar_caso)
    assert res.status_code == 201
    assert [c.aviso for c in _casos_guardados(entorno.db)] == [esperado]
    registro = capsys.readouterr()
    assert TEXTO not in registro.out + registro.err
    if esperado == "enviado":
        (correo,) = enviados
        assert (correo["To"], correo["Subject"]) == ("a@x.example, b@x.example", f"Caso de asistencia: {PLANTA}")
        assert correo.get_content() == (
            f"Hay un caso nuevo de asistencia técnica.\n\nPlanta: {PLANTA}\nMotivo: Medición dudosa\n\n"
            f"Verlo: https://app.datamaq.com.ar/asistencia/casos/{res.json()['id']}\n"
        )
