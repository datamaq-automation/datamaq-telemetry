"""tests/integration/test_sgc_registros_api.py — API de registros FR-15 y FR-17 con JWT, PAT y OAuth reales (#260)."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.application.use_cases.gestionar_registros_sgc import GestionarRegistrosSgcUseCase
from src.domain.telemetria.entities import Organizacion, Planta
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.auth_dependencies import (
    get_acceso_plantas_use_case,
    get_accesos_planta_repository,
    get_usuarios_repository,
)
from src.infrastructure.fastapi.dependencies import get_dispositivos_repository
from src.infrastructure.fastapi.dependencies_auth import get_oauth_repository
from src.infrastructure.fastapi.dependencies_sgc import get_registros_sgc_use_case
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.models import AuditLogModel, OrganizationModel, UserModel
from src.infrastructure.sqlalchemy.models_sgc import RegistroSgcModel
from src.infrastructure.sqlalchemy.models_tokens_mcp import TokenAccesoPersonalModel
from src.infrastructure.sqlalchemy.repositories.auditoria_repository import MySQLAuditoriaRepository
from tests.helpers.esquema import crear_esquema
from tests.helpers.registros_sgc import datos_fr15, datos_fr15_v04, datos_fr17, datos_fr17_v07

BASE = "/api/v1/sgc/registros"
PAT = "dmk_live_prueba_registros_sgc_0123456789"
ORG, PLANTA, DISPOSITIVO = "org-prueba", "planta-prueba", "disp-prueba"


class _Organizaciones:
    def obtener_por_id(self, organizacion_id: str) -> Organizacion | None:
        return Organizacion(id=ORG, nombre="Organización de prueba") if organizacion_id == ORG else None

    def listar_organizaciones(self) -> list[Organizacion]:
        return [Organizacion(id=ORG, nombre="Organización de prueba")]

    def obtener_planta_por_id(self, planta_id: str) -> Planta | None:
        return next((p for p in self.listar_plantas() if p.id == planta_id), None)

    def listar_plantas(self, organizacion_id: str | None = None) -> list[Planta]:
        return [Planta(id=PLANTA, organizacion_id=ORG, nombre="Planta de prueba")]


class _Dispositivos:
    def obtener_por_id(self, dispositivo_id: str) -> Any:
        plantas = {DISPOSITIVO: PLANTA, "disp-ajeno": "otra-planta"}
        return SimpleNamespace(planta_id=plantas[dispositivo_id]) if dispositivo_id in plantas else None


@dataclass
class Entorno:
    client: TestClient
    db: Session

    def pedir(self, metodo: str, ruta: str = "", **kwargs: Any) -> Any:
        return self.client.request(metodo, BASE + ruta, headers=_jwt("usr-sa", "superadmin"), **kwargs)

    def crear(self, tipo: str = "FR-15", datos: dict[str, Any] | None = None) -> str:
        cuerpo = {"tipo": tipo, "planta_id": PLANTA, "dispositivo_id": DISPOSITIVO, "datos": datos or {}}
        res = self.pedir("POST", json=cuerpo)
        assert res.status_code == 201, res.text
        return res.json()["id"]

    def acciones(self) -> list[str]:
        consulta = select(AuditLogModel.accion).where(AuditLogModel.categoria == "SGC")
        return list(self.db.execute(consulta.order_by(AuditLogModel.secuencia)).scalars())


def _jwt(usuario_id: str, rol: str, client_id: str | None = None) -> dict[str, str]:
    token = JwtTokenService(get_settings().API_SECRET_KEY).generar(
        usuario_id=usuario_id,
        usuario=usuario_id,
        expira_en=datetime.now(timezone.utc) + timedelta(hours=1),
        rol=rol,
        organizacion_id=ORG if rol == "operador" else None,
        client_id=client_id,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def entorno(monkeypatch: pytest.MonkeyPatch) -> Iterator[Entorno]:
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    get_settings.cache_clear()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    fabrica = sessionmaker(autoflush=False, bind=engine)
    db = fabrica()
    db.add(OrganizationModel(id=ORG, nombre="Organización de prueba"))
    db.flush()
    for usuario_id, rol, org in (("usr-op", "operador", ORG), ("usr-sa", "superadmin", None)):
        db.add(
            UserModel(
                id=usuario_id, username=usuario_id, password_hash="x", role=rol, organization_id=org, is_active=True
            )
        )
    db.flush()
    db.add(
        TokenAccesoPersonalModel(
            usuario_id="usr-sa",
            nombre="PAT de superadmin",
            prefijo=PAT[:16],
            token_hash=hashlib.sha256(PAT.encode()).hexdigest(),
            expira_en=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    db.commit()

    organizaciones = _Organizaciones()
    for modulo in ("routes.sgc_registros_router", "planta_ownership"):
        ruta = f"src.infrastructure.fastapi.{modulo}.repo_organizaciones_resuelto"
        monkeypatch.setattr(ruta, lambda *_: organizaciones)
    monkeypatch.setattr("src.infrastructure.fastapi.auditoria_superadmin.get_session_factory", lambda: fabrica)

    def _db() -> Iterator[Session]:
        try:
            yield db
        finally:
            db.rollback()

    app = create_app()
    app.dependency_overrides[get_db_session] = _db
    app.dependency_overrides[get_acceso_plantas_use_case] = lambda: GestionarAccesoPlantasUseCase(
        get_accesos_planta_repository(db),
        organizaciones,  # type: ignore[arg-type]
        get_usuarios_repository(db),
    )
    app.dependency_overrides[get_dispositivos_repository] = _Dispositivos
    app.dependency_overrides[get_oauth_repository] = lambda: SimpleNamespace(tiene_integracion_activa=lambda *_: True)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield Entorno(client, db)
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
        db.close()
        engine.dispose()


RUTAS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/plantillas/FR-15", None),
    ("GET", "", None),
    ("POST", "", {"tipo": "FR-15", "planta_id": PLANTA, "dispositivo_id": DISPOSITIVO}),
    ("GET", "/{id}", None),
    ("PATCH", "/{id}", {"datos": {"ntp": "intruso"}}),
    ("POST", "/{id}/liberar", None),
    ("POST", "/{id}/no-liberar", {"motivo": "intruso"}),
    ("POST", "/{id}/reemplazos", {"motivo": "intruso"}),
]


def test_la_lista_de_rutas_probadas_esta_completa(entorno: Entorno) -> None:
    declaradas = {
        (metodo.upper(), ruta.removeprefix(BASE).replace("{registro_id}", "{id}").replace("{tipo}", "FR-15"))
        for ruta, metodos in entorno.client.app.openapi()["paths"].items()  # type: ignore[attr-defined]
        if ruta.startswith(BASE)
        for metodo in metodos
    }
    assert declaradas == {(metodo, ruta) for metodo, ruta, _ in RUTAS}


@pytest.mark.parametrize("identidad", ["operador", "oauth", "pat", "anonimo"])
@pytest.mark.parametrize(("metodo", "ruta", "cuerpo"), RUTAS)
def test_operador_oauth_y_pat_quedan_afuera(
    entorno: Entorno, identidad: str, metodo: str, ruta: str, cuerpo: dict[str, Any] | None
) -> None:
    registro_id = entorno.crear(datos=datos_fr15())
    headers = {
        "operador": _jwt("usr-op", "operador"),
        "oauth": _jwt("usr-sa", "superadmin", client_id="cliente-oauth"),
        "pat": {"Authorization": f"Bearer {PAT}"},
        "anonimo": {},
    }[identidad]

    res = entorno.client.request(metodo, BASE + ruta.format(id=registro_id), json=cuerpo, headers=headers)

    assert res.status_code == (401 if identidad == "anonimo" else 403), res.text
    assert registro_id not in res.text
    assert entorno.acciones() == ["SGC_REGISTRO_CREADO"]
    assert entorno.pedir("GET", f"/{registro_id}").json()["estado"] == "BORRADOR"


@pytest.mark.parametrize(("tipo", "datos"), [("FR-15", datos_fr15), ("FR-17", datos_fr17)])
def test_ciclo_completo_con_auditoria_de_cada_escritura(entorno: Entorno, tipo: str, datos: Any) -> None:
    registro_id = entorno.crear(tipo)

    incompleto = entorno.pedir("POST", f"/{registro_id}/liberar")
    assert incompleto.status_code == 422
    assert incompleto.json()["detail"]["codigo"] == "registro_incompleto"
    assert {"campo": "trabajo", "etiqueta": "Trabajo", "motivo": "falta completar"} in incompleto.json()["detail"][
        "problemas"
    ]

    assert entorno.pedir("PATCH", f"/{registro_id}", json={"datos": datos()}).status_code == 200
    liberado = entorno.pedir("POST", f"/{registro_id}/liberar")
    assert liberado.status_code == 200, liberado.text
    assert (liberado.json()["estado"], liberado.json()["cerrado_por"]) == ("LIBERADO", "usr-sa")

    leido = entorno.pedir("GET", f"/{registro_id}").json()
    assert leido["integridad_verificada"] is True
    assert leido["recepcion_pendiente"] is True
    assert leido["datos"] == datos()

    reemplazo = entorno.pedir("POST", f"/{registro_id}/reemplazos", json={"motivo": "Dato mal cargado"})
    assert reemplazo.status_code == 201
    nuevo_id = reemplazo.json()["id"]
    assert entorno.pedir("POST", f"/{registro_id}/reemplazos", json={"motivo": "Otra vez"}).status_code == 409
    assert entorno.pedir("POST", f"/{nuevo_id}/no-liberar", json={"motivo": "Falta una prueba"}).status_code == 200
    assert entorno.pedir("GET", f"/{registro_id}").json()["reemplazado_por_id"] == nuevo_id

    assert entorno.acciones() == [
        "SGC_REGISTRO_CREADO",
        "SGC_REGISTRO_EDITADO",
        "SGC_REGISTRO_LIBERADO",
        "SGC_REGISTRO_REEMPLAZADO",
        "SGC_REGISTRO_NO_LIBERADO",
    ]
    assert MySQLAuditoriaRepository(entorno.db).verificar_integridad().valido


@pytest.mark.parametrize("cierre", [("liberar", None), ("no-liberar", {"motivo": "Falla"})])
def test_registro_cerrado_no_se_modifica_ni_se_borra(entorno: Entorno, cierre: tuple[str, Any]) -> None:
    registro_id = entorno.crear(datos=datos_fr15())
    assert entorno.pedir("POST", f"/{registro_id}/{cierre[0]}", json=cierre[1]).status_code == 200
    antes = entorno.pedir("GET", f"/{registro_id}").json()
    acciones = entorno.acciones()

    assert entorno.pedir("PATCH", f"/{registro_id}", json={"datos": {"ntp": "otro"}}).status_code == 409
    assert entorno.pedir("POST", f"/{registro_id}/liberar").status_code == 409
    assert entorno.pedir("POST", f"/{registro_id}/no-liberar", json={"motivo": "x"}).status_code == 409
    assert entorno.pedir("DELETE", f"/{registro_id}").status_code == 405

    assert entorno.pedir("GET", f"/{registro_id}").json() == antes
    assert entorno.acciones() == acciones


@pytest.mark.parametrize(("a", "b", "campo"), [(499, 499, "conteo_a"), (500, 506, "conteo_b"), (500, 494, "conteo_b")])
def test_no_se_libera_con_conteo_fuera_de_criterio(entorno: Entorno, a: int, b: int, campo: str) -> None:
    registro_id = entorno.crear(datos={**datos_fr15(), "conteo_a": a, "conteo_b": b})
    res = entorno.pedir("POST", f"/{registro_id}/liberar")
    assert res.status_code == 422
    assert [p["campo"] for p in res.json()["detail"]["problemas"]] == [campo]
    assert entorno.pedir("GET", f"/{registro_id}").json()["estado"] == "BORRADOR"


def test_sin_auditoria_no_hay_escritura(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> None:
    def _falla(*_: Any) -> None:
        raise RuntimeError("auditoría caída")

    registro_id = entorno.crear()
    monkeypatch.setattr(MySQLAuditoriaRepository, "registrar", _falla)
    assert entorno.pedir("PATCH", f"/{registro_id}", json={"datos": {"ntp": "x"}}).status_code == 500
    assert entorno.pedir("GET", f"/{registro_id}").json()["datos"] == {}


def test_una_alteracion_directa_en_la_base_se_detecta(entorno: Entorno) -> None:
    registro_id = entorno.crear(datos=datos_fr15())
    entorno.pedir("POST", f"/{registro_id}/liberar")
    entorno.db.execute(update(RegistroSgcModel).values(datos_json={**datos_fr15(), "conteo_b": 500}))
    entorno.db.commit()
    assert entorno.pedir("GET", f"/{registro_id}").json()["integridad_verificada"] is False


def test_filtros_plantilla_y_errores_de_entrada(entorno: Entorno) -> None:
    fr15, fr17 = entorno.crear("FR-15"), entorno.crear("FR-17")
    entorno.pedir("POST", f"/{fr17}/no-liberar", json={"motivo": "Prueba"})

    def ids(**filtro: Any) -> set[str]:
        return {r["id"] for r in entorno.pedir("GET", params=filtro).json()}

    assert ids() == {fr15, fr17}
    assert ids(tipo="FR-15") == {fr15}
    assert ids(estado="NO_LIBERADO") == {fr17}
    assert ids(planta_id=PLANTA, dispositivo_id=DISPOSITIVO) == {fr15, fr17}
    assert ids(planta_id="otra") == set()
    assert len(ids(limite=1, offset=1)) == 1

    plantilla = entorno.pedir("GET", "/plantillas/FR-17").json()
    assert plantilla["version"] == "0.17"
    assert {c["clave"] for c in plantilla["campos"]} >= set(datos_fr17())

    base = {"tipo": "FR-15", "planta_id": PLANTA, "dispositivo_id": DISPOSITIVO}
    assert entorno.pedir("POST", json={**base, "planta_id": "inexistente"}).status_code == 404
    assert entorno.pedir("POST", json={**base, "dispositivo_id": "disp-ajeno"}).status_code == 404
    assert entorno.pedir("POST", json={**base, "tipo": "FR-16"}).status_code == 422
    invalido = entorno.pedir("POST", json={**base, "datos": {"inventado": 1}})
    assert (invalido.status_code, invalido.json()["detail"]["codigo"]) == (422, "datos_invalidos")
    for metodo, sufijo, cuerpo in (
        ("GET", "", None),
        ("PATCH", "", {"datos": {"ntp": "x"}}),
        ("POST", "/liberar", None),
    ):
        assert entorno.pedir(metodo, f"/no-existe{sufijo}", json=cuerpo).status_code == 404


def test_las_lecturas_de_registros_de_un_cliente_quedan_auditadas(entorno: Entorno) -> None:
    registro_id = entorno.crear()
    entorno.pedir("GET", f"/{registro_id}")
    entorno.pedir("GET")
    consulta = select(AuditLogModel).where(AuditLogModel.recurso_tipo == "sgc_registro")
    lecturas = [e for e in entorno.db.execute(consulta).scalars() if e.accion == "LECTURA_SUPERADMIN_ORGANIZACION"]
    assert [e.metadatos["registros"] for e in lecturas if e.metadatos] == [[registro_id], [registro_id]]


@pytest.mark.parametrize(
    ("tipo", "version", "datos"), [("FR-15", "0.4", datos_fr15_v04), ("FR-17", "0.7", datos_fr17_v07)]
)
def test_un_registro_guardado_con_la_version_anterior_se_lee(
    entorno: Entorno, tipo: str, version: str, datos: Any
) -> None:
    registro_id = entorno.crear(tipo)
    entorno.db.execute(update(RegistroSgcModel).values(plantilla_version=version, datos_json=datos()))
    entorno.db.commit()

    assert entorno.pedir("POST", f"/{registro_id}/liberar").status_code == 200
    leido = entorno.pedir("GET", f"/{registro_id}").json()
    assert (leido["plantilla_version"], leido["datos"]) == (version, datos())
    assert leido["integridad_verificada"] is True
    assert [r["id"] for r in entorno.pedir("GET").json()] == [registro_id]


@pytest.mark.mysql
def test_huella_y_reemplazo_en_mysql(mysql_session: Session) -> None:
    """MySQL normaliza JSON y trunca DATETIME: la huella tiene que coincidir después de ir y volver."""
    from src.application.dtos.sgc_registros_dto import ActorSgcDTO, CrearRegistroSgcRequestDTO
    from src.domain.sgc.plantillas_registros import TipoRegistroSgc

    use_case: GestionarRegistrosSgcUseCase = get_registros_sgc_use_case(mysql_session)
    actor = ActorSgcDTO(usuario_id=None, nombre="Dueño de prueba")
    for tipo, datos in ((TipoRegistroSgc.FR_15, datos_fr15()), (TipoRegistroSgc.FR_17, datos_fr17())):
        creado = use_case.crear(
            CrearRegistroSgcRequestDTO(tipo=tipo, planta_id=PLANTA, dispositivo_id=DISPOSITIVO, datos=datos), actor
        )
        use_case.liberar(creado.id, actor)
        mysql_session.expire_all()
        assert use_case.obtener(creado.id).integridad_verificada is True
        reemplazo = use_case.reemplazar(creado.id, "Corrección", actor)
        mysql_session.expire_all()
        assert use_case.obtener(creado.id).reemplazado_por_id == reemplazo.id
