"""tests/integration/test_roles_y_costos_api.py — Rol `admin` y bloqueo de importes al operador (Issue #318).

Tres roles contra cada ruta con importes, con el interruptor apagado y encendido, por JWT, OAuth, PAT, MCP y WebSocket.
Los usuarios, accesos y tokens son reales sobre SQLite; los casos de uso que calculan importes devuelven un valor fijo.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.dtos.analitica_dto import AnaliticaPenalizacionesPlantaDTO, OptimizacionCSCResponseDTO
from src.application.dtos.factura_dtos import DiagnosticoFacturaDTO, FacturaParseadaDTO
from src.application.dtos.plan_dto import PlanResponseDTO
from src.application.dtos.sge_dto import CostoEstimadoResponseDTO, FacturaDistribuidoraResponseDTO
from src.application.dtos.telemetria_dto import (
    AnaliticaCalidadEnergiaDTO,
    HistoricoInstantaneasDTO,
    LecturaInstantaneaDTO,
    MedicionFaseDTO,
    TelemetriaLatestResponseDTO,
)
from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.asistente.entities import RespuestaAsistente
from src.domain.auth.entities import AccesoPlantaUsuario
from src.domain.telemetria.entities import Organizacion, Planta
from src.domain.telemetria.value_objects import VisibilidadPlan
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi import dependencies as deps
from src.infrastructure.fastapi import device_ownership, server
from src.infrastructure.fastapi.acceso_costos import MOTIVO_IMPORTE_RESERVADO, es_campo_de_importe
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case, get_usuarios_repository
from src.infrastructure.fastapi.dependencies_auth import get_oauth_repository
from src.infrastructure.fastapi.routes import facturas_router, sge_router
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.models import OrganizationModel, UserModel
from src.infrastructure.sqlalchemy.models_tokens_mcp import TokenAccesoPersonalModel
from tests.helpers.esquema import crear_esquema
from tools.mcp.server import (
    datamaq_consultar_calidad_enre628,
    datamaq_consultar_facturas_distribuidora,
    datamaq_consultar_penalizaciones,
    datamaq_optimizar_capacidad_convenida,
    set_client,
)

ORG, OTRA_ORG = "org-prueba", "org-ajena"
PLANTA, PLANTA_SIN_ASIGNAR, PLANTA_AJENA = "planta-prueba", "planta-sin-asignar", "planta-ajena"
DISPOSITIVO, DISPOSITIVO_AJENO = "disp-prueba", "disp-ajeno"
IMPORTE = 987654.32
AHORA = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
ROLES = ("operador", "admin", "superadmin")
IDENTIDADES = ("jwt", "oauth", "pat")

SGE, ANALITICA = f"/api/v1/sge/plantas/{PLANTA}", "/api/v1/analitica"
PDF = {"files": {"file": ("factura.pdf", b"%PDF-1.4 prueba", "application/pdf")}}
FACTURA = {"json": {"distribuidora": "EDELAP", "totalAPagarArs": IMPORTE}}
RUTAS_DEDICADAS: list[tuple[str, str, dict[str, Any]]] = [
    ("GET", f"{SGE}/facturas-distribuidora", {}),
    ("GET", f"{SGE}/costo-estimado", {}),
    ("GET", f"{ANALITICA}/optimizacion-csc/{PLANTA}", {}),
    ("POST", "/api/v1/facturas/parsear-pdf", PDF),
    ("POST", "/api/v1/facturas/generar-informe", FACTURA),
    ("POST", "/api/v1/asistente/preguntar", {"json": {"pregunta": "¿Cuánto pago?"}}),
]
RUTAS_MIXTAS = [
    f"/api/v1/telemetria/latest/{DISPOSITIVO}",
    f"/api/v1/telemetria/instantaneous/{DISPOSITIVO}",
    f"{ANALITICA}/penalizaciones/planta?planta_id={PLANTA}",
    f"{ANALITICA}/penalizaciones/planta?planta_id={PLANTA}&periodo_facturacion=2026-10",
    "/api/v1/planes",
]


class _Organizaciones:
    def obtener_por_id(self, organizacion_id: str) -> Organizacion | None:
        return Organizacion(id=organizacion_id, nombre="Prueba") if organizacion_id in (ORG, OTRA_ORG) else None

    def listar_organizaciones(self) -> list[Organizacion]:
        return [Organizacion(id=o, nombre="Prueba") for o in (ORG, OTRA_ORG)]

    def obtener_planta_por_id(self, planta_id: str) -> Planta | None:
        return next((p for p in self.listar_plantas() if p.id == planta_id), None)

    def listar_plantas(self, organizacion_id: str | None = None) -> list[Planta]:
        plantas = ((PLANTA, ORG), (PLANTA_SIN_ASIGNAR, ORG), (PLANTA_AJENA, OTRA_ORG))
        return [Planta(id=p, organizacion_id=o, nombre=p) for p, o in plantas if organizacion_id in (None, o)]


class _Dispositivos:
    def obtener_por_id(self, dispositivo_id: str) -> Any:
        plantas = {DISPOSITIVO: PLANTA, DISPOSITIVO_AJENO: PLANTA_AJENA}
        return SimpleNamespace(planta_id=plantas[dispositivo_id]) if dispositivo_id in plantas else None

    def obtener_por_uid(self, *_: Any, **__: Any) -> None:
        return None


class _Accesos:
    """Todos los usuarios de cliente tienen fila para la planta propia y, por error de carga, para la ajena."""

    def listar_por_usuario(self, usuario_id: str) -> list[AccesoPlantaUsuario]:
        if usuario_id.startswith("sin-plantas"):
            return []
        return [AccesoPlantaUsuario(usuario_id, p) for p in (PLANTA, PLANTA_AJENA)]


def _lectura() -> LecturaInstantaneaDTO:
    fase = MedicionFaseDTO()
    return LecturaInstantaneaDTO(
        dispositivo_id=DISPOSITIVO, registrado_en=AHORA, fase_r=fase, fase_s=fase, fase_t=fase, analitica=_analitica()
    )


def _analitica() -> AnaliticaCalidadEnergiaDTO:
    return AnaliticaCalidadEnergiaDTO(penalizacion_estimada_ars=IMPORTE, recargo_porcentaje=12.5)


def _penalizaciones(planta_id: str, periodo_dias: int, periodo_facturacion: str | None) -> Any:
    return AnaliticaPenalizacionesPlantaDTO(
        planta_id=planta_id,
        periodo_dias=periodo_dias,
        disponible=True,
        intervalos_bajo_fp_count=None if periodo_facturacion else 42,
        horas_bajo_fp=None if periodo_facturacion else 3.5,
        penalizacion_estimada_ars=IMPORTE,
        periodo_facturacion=periodo_facturacion,
        timestamp_calculo=AHORA,
    )


def _fijar_casos_de_uso(app: FastAPI) -> None:
    factura = FacturaDistribuidoraResponseDTO(
        id="f-1",
        planta_id=PLANTA,
        periodo="2026-10",
        proveedor="EDELAP",
        tipo_dato="energia",
        numero_factura="1",
        importe_total_ars=IMPORTE,
    )
    costo = CostoEstimadoResponseDTO(planta_id=PLANTA, periodo_actual="2026-12", costo_energia_ars=IMPORTE)
    csc = OptimizacionCSCResponseDTO(
        planta_id=PLANTA,
        distribuidora="EDELAP",
        esquema_potencia="CSC",
        csc_actual_kw=100.0,
        csc_recomendada_kw=80.0,
        ahorro_anual_estimado_ars=IMPORTE,
        costo_actual_anual_ars=IMPORTE,
        costo_optimizado_anual_ars=IMPORTE,
        meses_analizados=12,
        descargo_legal="Prueba",
    )
    plan = PlanResponseDTO(
        id="p-1",
        nombre="Plan",
        descripcion="Prueba",
        precio_mensual_ars=Decimal(str(IMPORTE)),
        visibilidad=VisibilidadPlan.PUBLICO,
        retencion_dias=30,
        granularidad_minutos=5,
        max_dispositivos=3,
        canales_notificacion=[],
        creado_en=AHORA,
        actualizado_en=AHORA,
    )
    ultima = TelemetriaLatestResponseDTO(device_id=DISPOSITIVO, instantanea=_lectura(), analitica=_analitica())
    telemetria = SimpleNamespace(
        obtener_ultima_telemetria=lambda *_, **__: ultima,
        historico_instantaneas=lambda **_: HistoricoInstantaneasDTO(lecturas=[_lectura()] * 2, datos_desde=AHORA),
        potencia_activa_historica=lambda *_, **__: [],
    )
    casos: dict[Callable[..., Any], Any] = {
        sge_router.get_consultar_historico_facturas_use_case: SimpleNamespace(ejecutar=lambda **_: [factura]),
        sge_router.get_consultar_costo_estimado_use_case: SimpleNamespace(ejecutar=lambda **_: costo),
        deps.get_recomendar_capacidad_convenida_use_case: SimpleNamespace(ejecutar=lambda **_: csc),
        deps.get_consultar_analitica_planta_use_case: SimpleNamespace(obtener_penalizaciones=_penalizaciones),
        deps.get_telemetria_use_case: telemetria,
        deps.get_planes_use_case: SimpleNamespace(listar_catalogo=lambda **_: [plan]),
        facturas_router.get_parsear_factura_pdf_use_case: SimpleNamespace(
            ejecutar=lambda _: FacturaParseadaDTO(distribuidora="EDELAP", total_a_pagar_ars=IMPORTE)
        ),
        facturas_router.get_generar_diagnostico_factura_use_case: SimpleNamespace(
            ejecutar=lambda _: DiagnosticoFacturaDTO(resumen_ejecutivo=f"Total ARS {IMPORTE}")
        ),
        deps.get_procesar_pregunta_asistente_use_case: SimpleNamespace(
            ejecutar=lambda **_: RespuestaAsistente(texto=f"ARS {IMPORTE}", intencion="COSTOS")
        ),
    }
    for dependencia, falso in casos.items():
        app.dependency_overrides[dependencia] = lambda falso=falso: falso


def _pat(usuario_id: str) -> str:
    return f"dmk_live_prueba_costos_{usuario_id}_0123456789"


@dataclass
class Entorno:
    app: FastAPI
    client: TestClient
    db: Session

    def token(self, usuario_id: str, identidad: str = "jwt", rol: str | None = None, org: str | None = ORG) -> str:
        if identidad == "pat":
            return _pat(usuario_id)
        rol_token = rol or usuario_id.removeprefix("usr-")
        return JwtTokenService(get_settings().API_SECRET_KEY).generar(
            usuario_id=usuario_id,
            usuario=usuario_id,
            expira_en=datetime.now(timezone.utc) + timedelta(hours=1),
            rol=rol_token,
            organizacion_id=None if rol_token == "superadmin" else org,
            client_id="cliente-oauth" if identidad == "oauth" else None,
        )

    def pedir(self, token: str, metodo: str, ruta: str, **kwargs: Any) -> httpx.Response:
        return self.client.request(metodo, ruta, headers={"Authorization": f"Bearer {token}"}, **kwargs)

    def cambiar_rol(self, usuario_id: str, rol: str) -> None:
        self.db.execute(update(UserModel).where(UserModel.id == usuario_id).values(role=rol))
        self.db.commit()


@pytest.fixture(scope="module")
def monkeypatch_modulo() -> Iterator[pytest.MonkeyPatch]:
    with pytest.MonkeyPatch.context() as parche:
        yield parche


@pytest.fixture(scope="module")
def entorno(monkeypatch_modulo: pytest.MonkeyPatch) -> Iterator[Entorno]:
    """Una sola app y una sola base por módulo: ningún test deja cambios (los de rol se revierten)."""
    monkeypatch = monkeypatch_modulo
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("API_SECRET_KEY", "clave-de-prueba-solo-para-roles-y-costos-0123456789")
    get_settings.cache_clear()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    fabrica = sessionmaker(autoflush=False, bind=engine)
    db = fabrica()
    db.add_all([OrganizationModel(id=ORG, nombre="Prueba"), OrganizationModel(id=OTRA_ORG, nombre="Ajena")])
    db.flush()
    usuarios = [(f"usr-{rol}", rol, None if rol == "superadmin" else ORG) for rol in ROLES]
    usuarios += [("sin-plantas", "admin", ORG), ("sin-org", "admin", None)]
    for usuario_id, rol, org in usuarios:
        db.add(
            UserModel(
                id=usuario_id, username=usuario_id, password_hash="x", role=rol, organization_id=org, is_active=True
            )
        )
        db.flush()
        db.add(
            TokenAccesoPersonalModel(
                usuario_id=usuario_id,
                nombre="PAT de prueba",
                prefijo=_pat(usuario_id)[:16],
                token_hash=hashlib.sha256(_pat(usuario_id).encode()).hexdigest(),
                expira_en=datetime.now(timezone.utc) + timedelta(days=1),
            )
        )
    db.commit()

    organizaciones = _Organizaciones()
    monkeypatch.setattr(
        "src.infrastructure.fastapi.planta_ownership.repo_organizaciones_resuelto", lambda *_, **__: organizaciones
    )
    monkeypatch.setattr(device_ownership, "repo_dispositivos_resuelto", lambda _db: _Dispositivos())
    monkeypatch.setattr(
        device_ownership,
        "_resolver_organizacion_planta",
        lambda planta_id: getattr(organizaciones.obtener_planta_por_id(planta_id), "organizacion_id", None),
    )
    monkeypatch.setattr("src.infrastructure.fastapi.auditoria_superadmin.get_session_factory", lambda: fabrica)
    monkeypatch.setattr(
        "src.infrastructure.fastapi.routes.telemetria_router.calcular_potencia_referencia", lambda *_: None
    )

    def _db() -> Iterator[Session]:
        try:
            yield db
        finally:
            db.rollback()

    app = server.create_app()
    app.dependency_overrides[get_db_session] = _db
    app.dependency_overrides[get_acceso_plantas_use_case] = lambda: GestionarAccesoPlantasUseCase(
        _Accesos(),  # type: ignore[arg-type]
        organizaciones,  # type: ignore[arg-type]
        get_usuarios_repository(db),
    )
    app.dependency_overrides[get_oauth_repository] = lambda: SimpleNamespace(tiene_integracion_activa=lambda *_: True)
    _fijar_casos_de_uso(app)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield Entorno(app, client, db)
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
        db.close()
        engine.dispose()


@pytest.fixture
def interruptor(entorno: Entorno) -> Iterator[Callable[[bool], None]]:
    with pytest.MonkeyPatch.context() as parche:

        def fijar(encendido: bool) -> None:
            parche.setenv("COSTOS_BLOQUEADOS_A_OPERADOR", str(encendido).lower())
            get_settings.cache_clear()

        yield fijar
    get_settings.cache_clear()


@pytest.fixture
def bloqueo(interruptor: Callable[[bool], None]) -> None:
    interruptor(True)


@pytest.fixture(autouse=True)
def _restaurar_cliente_mcp() -> Iterator[None]:
    yield
    set_client(None)


def _importes(valor: Any) -> list[Any]:
    if isinstance(valor, dict):
        propios = [v for k, v in valor.items() if es_campo_de_importe(k)]
        return propios + [i for v in valor.values() for i in _importes(v)]
    return [i for v in valor for i in _importes(v)] if isinstance(valor, list) else []


# --- Interruptor apagado: nada cambia ---


def test_el_interruptor_viene_apagado() -> None:
    from src.infrastructure.settings.config import Settings

    assert Settings.model_fields["COSTOS_BLOQUEADOS_A_OPERADOR"].default is False


@pytest.mark.parametrize("rol", ROLES)
def test_apagado_todos_los_roles_ven_importes(entorno: Entorno, rol: str) -> None:
    token = entorno.token(f"usr-{rol}")
    rutas = [*RUTAS_DEDICADAS, *(("GET", ruta, {}) for ruta in RUTAS_MIXTAS)]
    if rol == "superadmin":  # el asistente exige organización: 404 al superadmin, como antes
        rutas = [r for r in rutas if "asistente" not in r[1]]
    for metodo, ruta, cuerpo in rutas:
        res = entorno.pedir(token, metodo, ruta, **cuerpo)
        assert res.status_code == 200, (ruta, res.text)
        assert "987654" in res.text, ruta


# --- Interruptor encendido ---


@pytest.mark.usefixtures("bloqueo")
@pytest.mark.parametrize("identidad", IDENTIDADES)
@pytest.mark.parametrize("rol", ROLES)
def test_encendido_rutas_dedicadas_403_solo_al_operador(entorno: Entorno, rol: str, identidad: str) -> None:
    token = entorno.token(f"usr-{rol}", identidad)
    for metodo, ruta, cuerpo in RUTAS_DEDICADAS:
        res = entorno.pedir(token, metodo, ruta, **cuerpo)
        if rol == "operador":
            assert res.status_code == 403, (ruta, res.text)
            assert "987654" not in res.text
        elif rol == "superadmin" and "asistente" in ruta:
            assert res.status_code == 404
        else:
            assert res.status_code == 200, (ruta, res.text)
            assert "987654" in res.text


@pytest.mark.usefixtures("bloqueo")
@pytest.mark.parametrize("identidad", IDENTIDADES)
@pytest.mark.parametrize("rol", ROLES)
def test_encendido_rutas_mixtas_sin_importes_solo_para_el_operador(entorno: Entorno, rol: str, identidad: str) -> None:
    token = entorno.token(f"usr-{rol}", identidad)
    for ruta in RUTAS_MIXTAS:
        res = entorno.pedir(token, "GET", ruta)
        assert res.status_code == 200, (ruta, res.text)
        importes = _importes(res.json())
        assert importes, ruta
        if rol == "operador":
            assert set(importes) == {None}, ruta
            assert "987654" not in res.text
        else:
            assert None not in importes, ruta


@pytest.mark.usefixtures("bloqueo")
def test_el_operador_conserva_los_datos_tecnicos(entorno: Entorno) -> None:
    token = entorno.token("usr-operador")
    ultima = entorno.pedir(token, "GET", RUTAS_MIXTAS[0]).json()
    assert ultima["analitica"]["recargo_porcentaje"] == 12.5

    ventana = entorno.pedir(token, "GET", RUTAS_MIXTAS[2]).json()
    assert (ventana["disponible"], ventana["horas_bajo_fp"], ventana["intervalos_bajo_fp_count"]) == (True, 3.5, 42)
    assert ventana["motivo_no_disponible"] == MOTIVO_IMPORTE_RESERVADO

    periodo = entorno.pedir(token, "GET", RUTAS_MIXTAS[3]).json()
    assert (periodo["disponible"], periodo["motivo_no_disponible"]) == (False, MOTIVO_IMPORTE_RESERVADO)


# --- Vale el rol vigente del usuario, no el del token ---


@pytest.mark.usefixtures("bloqueo")
@pytest.mark.parametrize("identidad", IDENTIDADES)
def test_un_cambio_de_rol_vale_con_el_token_ya_emitido(entorno: Entorno, identidad: str) -> None:
    ruta = f"{SGE}/facturas-distribuidora"
    del_operador, del_admin = entorno.token("usr-operador", identidad), entorno.token("usr-admin", identidad)

    try:
        entorno.cambiar_rol("usr-operador", "admin")
        entorno.cambiar_rol("usr-admin", "operador")
        assert entorno.pedir(del_operador, "GET", ruta).status_code == 200
        assert entorno.pedir(del_admin, "GET", ruta).status_code == 403
    finally:
        entorno.cambiar_rol("usr-operador", "operador")
        entorno.cambiar_rol("usr-admin", "admin")


@pytest.mark.usefixtures("bloqueo")
def test_token_oauth_de_un_usuario_inexistente_no_ve_costos(entorno: Entorno) -> None:
    token = entorno.token("borrado", "oauth", rol="admin")
    assert entorno.pedir(token, "POST", "/api/v1/facturas/generar-informe", **FACTURA).status_code == 403


@pytest.mark.usefixtures("bloqueo")
def test_si_la_base_falla_se_niega(entorno: Entorno) -> None:
    from src.infrastructure.fastapi.acceso_costos import puede_ver_costos

    class _Roto:
        def obtener_por_id(self, _: str) -> None:
            raise RuntimeError("base caída")

    assert puede_ver_costos({"sub": "usr-admin", "rol": "admin", "org": ORG}, _Roto()) is False  # type: ignore[arg-type]


# --- Aislamiento del admin ---


@pytest.mark.usefixtures("bloqueo")
@pytest.mark.parametrize("identidad", IDENTIDADES)
@pytest.mark.parametrize("planta", [PLANTA_AJENA, PLANTA_SIN_ASIGNAR])
def test_admin_no_ve_otra_organizacion_ni_una_planta_sin_asignar(entorno: Entorno, planta: str, identidad: str) -> None:
    token = entorno.token("usr-admin", identidad)
    for ruta in (
        f"/api/v1/sge/plantas/{planta}/facturas-distribuidora",
        f"/api/v1/sge/plantas/{planta}/costo-estimado",
        f"{ANALITICA}/optimizacion-csc/{planta}",
        f"{ANALITICA}/penalizaciones/planta?planta_id={planta}",
        f"/api/v1/telemetria/latest/{DISPOSITIVO_AJENO}",
    ):
        assert entorno.pedir(token, "GET", ruta).status_code == 404, ruta


@pytest.mark.usefixtures("bloqueo")
@pytest.mark.parametrize("usuario_id", ["sin-plantas", "sin-org"])
def test_admin_sin_plantas_o_sin_organizacion_no_ve_nada(entorno: Entorno, usuario_id: str) -> None:
    token = entorno.token(usuario_id, rol="admin", org=ORG if usuario_id == "sin-plantas" else None)
    for ruta in (f"{SGE}/facturas-distribuidora", RUTAS_MIXTAS[0], RUTAS_MIXTAS[2]):
        assert entorno.pedir(token, "GET", ruta).status_code in (403, 404), ruta
    if usuario_id == "sin-org":
        assert entorno.pedir(token, "POST", "/api/v1/facturas/generar-informe", **FACTURA).status_code == 403


@pytest.mark.parametrize("rol", ["admin", "operador"])
def test_los_roles_de_cliente_no_administran_usuarios(entorno: Entorno, rol: str) -> None:
    res = entorno.pedir(
        entorno.token(f"usr-{rol}"), "PATCH", "/api/v1/usuarios/usr-operador/rol", json={"rol": "admin"}
    )
    assert res.status_code == 403


# --- MCP: llama a la API con el token del usuario ---


@pytest.mark.usefixtures("bloqueo")
@pytest.mark.asyncio
@pytest.mark.parametrize("identidad", ["oauth", "pat"])
@pytest.mark.parametrize("rol", ROLES)
async def test_mcp_aplica_la_misma_regla(entorno: Entorno, rol: str, identidad: str) -> None:
    headers = {"Authorization": f"Bearer {entorno.token(f'usr-{rol}', identidad)}"}
    transporte = httpx.ASGITransport(app=entorno.app)
    async with httpx.AsyncClient(transport=transporte, base_url="http://datamaq.local", headers=headers) as cliente:
        set_client(cliente)
        dedicadas = (datamaq_consultar_facturas_distribuidora, datamaq_optimizar_capacidad_convenida)
        calidad = await datamaq_consultar_calidad_enre628(PLANTA)
        penalizaciones = await datamaq_consultar_penalizaciones(PLANTA)
        if rol == "operador":
            for herramienta in dedicadas:
                with pytest.raises(RuntimeError, match="403"):
                    await herramienta(PLANTA)
            assert calidad["recargo_proyectado_ars"] is None
            assert calidad["horas_bajo_fp"] == 3.5
            assert "987654" not in json.dumps([calidad, penalizaciones], default=str)
        else:
            for herramienta in dedicadas:
                assert "987654" in json.dumps(await herramienta(PLANTA), default=str)
            assert calidad["recargo_proyectado_ars"] == IMPORTE
            assert "987654" in json.dumps(penalizaciones, default=str)


# --- WebSocket ---


@pytest.mark.parametrize("encendido", [False, True])
@pytest.mark.parametrize("rol", ROLES)
def test_websocket_entrega_importes_segun_el_rol(
    entorno: Entorno,
    interruptor: Callable[[bool], None],
    monkeypatch: pytest.MonkeyPatch,
    rol: str,
    encendido: bool,
) -> None:
    interruptor(encendido)
    monkeypatch.setattr(server, "_resolver_contexto_evento", lambda _: (ORG, PLANTA))
    datos = {"analitica": {"penalizacion_estimada_ars": IMPORTE, "estado_fp": "CRITICO"}}
    headers = {"Authorization": f"Bearer {entorno.token(f'usr-{rol}')}"}

    with entorno.client.websocket_connect("/ws/live", headers=headers) as ws:
        # `accept` llega antes que el alta del cliente en la lista de difusión.
        limite = time.monotonic() + 5
        while not server.active_websockets and time.monotonic() < limite:
            time.sleep(0.01)
        server.websocket_broadcast_callback("pow/x/AABBCCDDEE01/inst", datos)
        recibido = ws.receive_json()["data"]["analitica"]

    oculto = encendido and rol == "operador"
    assert recibido == {"penalizacion_estimada_ars": None if oculto else IMPORTE, "estado_fp": "CRITICO"}
    assert datos["analitica"]["penalizacion_estimada_ars"] == IMPORTE  # no se altera el evento original


# --- Red de seguridad: ningún endpoint nuevo con importes queda sin revisar ---


def test_todo_endpoint_con_importes_esta_cubierto(entorno: Entorno) -> None:
    esquema = entorno.app.openapi()
    modelos = esquema["components"]["schemas"]

    def tiene_importe(nodo: Any, vistos: set[str]) -> bool:
        if isinstance(nodo, list):
            return any(tiene_importe(n, vistos) for n in nodo)
        if not isinstance(nodo, dict):
            return False
        nombre = str(nodo.get("$ref", "")).rpartition("/")[2]
        if nombre and nombre not in vistos:
            vistos.add(nombre)
            if any(map(es_campo_de_importe, modelos[nombre].get("properties", {}))) or tiene_importe(
                modelos[nombre], vistos
            ):
                return True
        return any(tiene_importe(v, vistos) for v in nodo.values())

    encontrados = {
        (metodo.upper(), ruta)
        for ruta, metodos in esquema["paths"].items()
        for metodo, operacion in metodos.items()
        if tiene_importe(operacion.get("responses", {}), set())
    }
    assert encontrados == {
        # 403 sin `costos:leer`
        ("GET", "/api/v1/sge/plantas/{planta_id}/facturas-distribuidora"),
        ("GET", "/api/v1/sge/plantas/{planta_id}/costo-estimado"),
        ("GET", "/api/v1/analitica/optimizacion-csc/{planta_id}"),
        ("POST", "/api/v1/facturas/parsear-pdf"),
        ("POST", "/api/v1/facturas/generar-informe"),
        # importe en null sin `costos:leer`
        ("GET", "/api/v1/telemetria/latest/{device_id}"),
        ("GET", "/api/v1/telemetria/instantaneous/{device_id}"),
        ("GET", "/api/v1/analitica/penalizaciones/planta"),
        ("GET", "/api/v1/planes"),
        # solo superadmin
        ("POST", "/api/v1/planes"),
    }, "Un endpoint nuevo devuelve importes: ponerle requiere_permiso_costos o sin_importes y sumarlo acá"
