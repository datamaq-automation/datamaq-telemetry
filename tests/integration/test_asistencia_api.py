"""tests/integration/test_asistencia_api.py — Asistencia técnica por HTTP, con repositorios reales sobre SQLite (#321)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.auth.entities import AccesoPlantaUsuario
from src.domain.telemetria.entities import Planta
from src.infrastructure.fastapi import server
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case, get_usuarios_repository
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.settings.config import get_settings
from src.infrastructure.sqlalchemy.database import Base, get_db_session
from src.infrastructure.sqlalchemy.models import DeviceAlertModel, DeviceModel, FacilityModel, OrganizationModel
from tests.helpers.esquema import crear_esquema

ORG, OTRA_ORG = "org-prueba", "org-ajena"
PLANTA, SIN_ASIGNAR, AJENA = "planta-prueba", "planta-sin-asignar", "planta-ajena"
PLANTAS = ((PLANTA, ORG), (SIN_ASIGNAR, ORG), (AJENA, OTRA_ORG))
RUTA = "/api/v1/asistencia/diagnosticos"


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

    def pedir(self, cuerpo: dict[str, Any], rol: str = "operador") -> httpx.Response:
        org = None if rol == "superadmin" else ORG
        self.app.dependency_overrides[get_usuario_actual] = lambda: {"sub": f"usr-{rol}", "rol": rol, "org": org}
        return self.client.post(RUTA, json=cuerpo)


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
    db.commit()
    organizaciones = _Organizaciones()
    monkeypatch.setattr(
        "src.infrastructure.fastapi.planta_ownership.repo_organizaciones_resuelto", lambda *_, **__: organizaciones
    )
    monkeypatch.setattr("src.infrastructure.fastapi.auditoria_superadmin.get_session_factory", lambda: fabrica)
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
