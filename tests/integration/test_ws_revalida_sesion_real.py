"""tests/integration/test_ws_revalida_sesion_real.py — El latido de /ws/live corta las sesiones que dejaron de valer (#141).

Los clientes se arman con `autenticar_cliente_ws`, como en producción, y no a mano: el defecto original era justamente que
esa función no guardaba los claims y el latido salteaba a todos.
"""

import asyncio
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine, delete, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.telemetria.entities import Planta
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi import server
from src.infrastructure.fastapi.server import WS_CLOSE_TOKEN_INVALIDO
from src.infrastructure.fastapi.ws_live import ConnectedClient, autenticar_cliente_ws
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.models import OrganizationModel, UserFacilityAccessModel, UserModel
from tests.helpers.esquema import crear_esquema

ORG, USUARIO = "org-prueba", "usr-op"


@dataclass
class Entorno:
    app: FastAPI
    db: Session

    def conectar(self, expira_en_s: int = 3600, rol: str = "operador") -> tuple[ConnectedClient | None, AsyncMock]:
        token = JwtTokenService(get_settings().API_SECRET_KEY).generar(
            usuario_id=USUARIO,
            usuario=USUARIO,
            expira_en=datetime.now(timezone.utc) + timedelta(seconds=expira_en_s),
            rol=rol,
            organizacion_id=ORG,
        )
        websocket = AsyncMock(app=self.app, cookies={}, headers={"authorization": f"Bearer {token}"})
        cliente = asyncio.run(autenticar_cliente_ws(websocket, get_settings(), "prueba"))
        if cliente is not None:
            server.active_websockets.append(cliente)
        return cliente, websocket

    def latido(self) -> None:
        asyncio.run(server._revalidar_sesiones_ws(self.app))

    def usuario(self, **valores: Any) -> None:
        self.db.execute(update(UserModel).where(UserModel.id == USUARIO).values(**valores))
        self.db.commit()


@pytest.fixture
def entorno(monkeypatch: pytest.MonkeyPatch) -> Iterator[Entorno]:
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("API_SECRET_KEY", "clave-de-prueba-solo-para-revalidar-sesiones-0123456789")
    get_settings.cache_clear()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    db = sessionmaker(bind=engine)()
    db.add(OrganizationModel(id=ORG, nombre="Prueba"))
    db.flush()
    db.add(
        UserModel(id=USUARIO, username=USUARIO, password_hash="x", role="operador", organization_id=ORG, is_active=True)
    )
    db.flush()
    db.add(UserFacilityAccessModel(user_id=USUARIO, facility_id="planta-1"))
    db.commit()
    plantas = [Planta(id=p, organizacion_id=ORG, nombre=p) for p in ("planta-1", "planta-2")]
    monkeypatch.setattr(
        "src.infrastructure.fastapi.planta_ownership.repo_organizaciones_resuelto",
        lambda *_, **__: SimpleNamespace(listar_plantas=lambda *_, **__: plantas),
    )

    def _db() -> Iterator[Session]:
        yield db

    app = FastAPI()
    app.dependency_overrides[get_db_session] = _db
    server.active_websockets.clear()
    try:
        yield Entorno(app, db)
    finally:
        server.active_websockets.clear()
        get_settings.cache_clear()
        db.close()
        engine.dispose()


def _cerrado(websocket: AsyncMock) -> bool:
    websocket.close.assert_awaited_once_with(code=WS_CLOSE_TOKEN_INVALIDO, reason="sesion_no_vigente")
    return not server.active_websockets


def test_sesion_revocada_se_cierra_en_el_siguiente_latido(entorno: Entorno) -> None:
    _, websocket = entorno.conectar()
    entorno.usuario(sesiones_revocadas_antes_de=datetime.now(timezone.utc) + timedelta(minutes=1))
    entorno.latido()
    assert _cerrado(websocket)


def test_usuario_dado_de_baja_se_cierra_en_el_siguiente_latido(entorno: Entorno) -> None:
    _, websocket = entorno.conectar()
    entorno.usuario(is_active=False)
    entorno.latido()
    assert _cerrado(websocket)


def test_token_vencido_se_cierra_en_el_siguiente_latido(entorno: Entorno) -> None:
    cliente, websocket = entorno.conectar(expira_en_s=2)
    assert cliente is not None
    time.sleep(2.1)
    entorno.latido()
    assert _cerrado(websocket)


def test_sesion_vigente_sigue_abierta(entorno: Entorno) -> None:
    cliente, websocket = entorno.conectar()
    entorno.latido()
    websocket.close.assert_not_awaited()
    assert server.active_websockets == [cliente]


def test_una_conexion_autenticada_sin_claims_se_cierra(entorno: Entorno) -> None:
    cliente, websocket = entorno.conectar()
    assert cliente is not None
    cliente.claims = None
    entorno.latido()
    assert _cerrado(websocket)


def test_con_auth_apagada_no_hay_sesion_que_revalidar(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    get_settings.cache_clear()
    cliente, websocket = entorno.conectar()
    entorno.latido()
    websocket.close.assert_not_awaited()
    assert server.active_websockets == [cliente]


def test_una_cuenta_dada_de_baja_no_puede_reconectar(entorno: Entorno) -> None:
    entorno.usuario(is_active=False)
    cliente, websocket = entorno.conectar()
    assert cliente is None
    websocket.close.assert_awaited_once_with(code=WS_CLOSE_TOKEN_INVALIDO, reason="token_invalido")


def test_si_la_base_falla_se_corta_sin_cerrar_la_sesion_del_usuario(entorno: Entorno) -> None:
    """4401 desloguea en la app. Un corte de base usa 1013 (reintentar): corta igual, pero la app reconecta sola."""
    _, websocket = entorno.conectar()

    def _caida() -> Iterator[Session]:
        raise RuntimeError("base caída")
        yield

    entorno.app.dependency_overrides[get_db_session] = _caida
    entorno.latido()
    websocket.close.assert_awaited_once_with(code=1013, reason="sesion_no_verificable")
    assert server.active_websockets == []


def test_el_latido_actualiza_plantas_y_costos(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COSTOS_BLOQUEADOS_A_OPERADOR", "true")
    get_settings.cache_clear()
    cliente, _ = entorno.conectar()
    assert cliente is not None
    assert (cliente.plantas_permitidas, cliente.ve_costos) == (frozenset({"planta-1"}), False)

    entorno.db.execute(delete(UserFacilityAccessModel))
    entorno.db.add(UserFacilityAccessModel(user_id=USUARIO, facility_id="planta-2"))
    entorno.usuario(role="admin")
    entorno.latido()

    assert (cliente.plantas_permitidas, cliente.ve_costos) == (frozenset({"planta-2"}), True)
