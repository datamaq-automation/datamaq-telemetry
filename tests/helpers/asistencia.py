"""tests/helpers/asistencia.py — App completa sobre SQLite para probar la asistencia técnica por HTTP."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.auth.entities import AccesoPlantaUsuario
from src.domain.telemetria.entities import Planta
from src.infrastructure.fastapi import server
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case, get_usuarios_repository
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.models import (
    DeviceModel,
    FacilityModel,
    OrganizationModel,
    UserModel,
)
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


@contextmanager
def entorno_asistencia() -> Iterator[Entorno]:
    """Una sola app por módulo: crearla es lo lento, y las pruebas no dependen de su orden."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        yield from _crear(monkeypatch)


def _crear(monkeypatch: pytest.MonkeyPatch) -> Iterator[Entorno]:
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
