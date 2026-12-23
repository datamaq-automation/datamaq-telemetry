"""tests/unit/test_roles_solo_lectura.py — Regresión de roles vigentes, aislamiento y sin invitado en producción.

Adaptado al modelo RBAC vigente (`src/domain/auth/rbac.py` y `docs/matriz-roles-permisos.md`):
- Existen tres roles vigentes (`superadmin`, `admin` y `operador`; decisión 2026-12-23).
- `operador` recibe 403 en endpoints de administración y planes; `invitado` recibe 403 en escritura.
- `superadmin` tiene visibilidad global; `operador` queda acotado a su organización/plantas.
- En producción (`APP_ENV="production"`), no existen rutas de invitado.
"""

import secrets
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from src.domain.auth.rbac import ROLES_VALIDOS as ROLES_RBAC
from src.domain.auth.services import roles_de_acceso_global
from src.infrastructure.fastapi.dependencies import (
    get_dispositivos_use_case,
    get_usuario_actual,
    requiere_rol_escritura,
    requiere_rol_superadmin,
)
from src.infrastructure.fastapi.device_ownership import verificar_propiedad_dispositivo
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import Settings
from src.infrastructure.sqlalchemy.database import get_db_session

ADMIN_Y_PLANES = [
    ("DELETE", "/api/v1/usuarios/usr-2"),
    ("PATCH", "/api/v1/usuarios/usr-2/rol"),
    ("POST", "/api/v1/planes"),
]


def _cliente(claims: dict[str, Any]) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_usuario_actual] = lambda: claims
    app.dependency_overrides[get_db_session] = lambda: MagicMock()
    app.dependency_overrides[get_dispositivos_use_case] = lambda: MagicMock()
    app.dependency_overrides[resolver_planta_permitida] = lambda planta_id=None: planta_id
    app.dependency_overrides[verificar_propiedad_dispositivo] = lambda: None
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("rol", ["admin", "operador"])
def test_guard_superadmin_rechaza_a_los_roles_de_cliente(rol: str) -> None:
    with pytest.raises(HTTPException) as exc:
        requiere_rol_superadmin({"rol": rol})
    assert exc.value.status_code == 403


def test_guard_escritura_admite_vigentes_y_rechaza_invitado() -> None:
    assert requiere_rol_escritura({"rol": "operador"}) == {"rol": "operador"}
    assert requiere_rol_escritura({"rol": "admin"}) == {"rol": "admin"}
    assert requiere_rol_escritura({"rol": "superadmin"}) == {"rol": "superadmin"}
    with pytest.raises(HTTPException) as exc:
        requiere_rol_escritura({"rol": "invitado"})
    assert exc.value.status_code == 403


@pytest.mark.parametrize("metodo,ruta", ADMIN_Y_PLANES)
@pytest.mark.parametrize("rol", ["admin", "operador"])
def test_roles_de_cliente_reciben_403_en_rutas_admin_y_planes(metodo: str, ruta: str, rol: str) -> None:
    client = _cliente({"sub": "u-cliente", "rol": rol, "org": "org-a"})
    respuesta = client.request(metodo, ruta, json={})
    assert respuesta.status_code == 403


def test_solo_existen_tres_roles_validos() -> None:
    from src.application.use_cases.autenticar_usuario import ROLES_VALIDOS

    assert set(ROLES_VALIDOS) == {"superadmin", "admin", "operador"}
    assert ROLES_RBAC == frozenset({"superadmin", "admin", "operador"})


def test_operador_lista_solo_su_organizacion_con_planta_asignada() -> None:
    use_case = MagicMock()
    use_case.listar_dispositivos.return_value = []

    app = create_app()
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u-op", "rol": "operador", "org": "org-a"}
    app.dependency_overrides[get_dispositivos_use_case] = lambda: use_case
    app.dependency_overrides[resolver_planta_permitida] = lambda planta_id="planta-a": planta_id
    client = TestClient(app)

    respuesta = client.get("/api/v1/dispositivos?planta_id=planta-a")

    assert respuesta.status_code == 200
    use_case.listar_dispositivos.assert_called_once()
    assert use_case.listar_dispositivos.call_args.kwargs["organizacion_id"] == "org-a"


def test_operador_sin_organizacion_no_lista_nada() -> None:
    use_case = MagicMock()
    app = create_app()
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u-op", "rol": "operador"}
    app.dependency_overrides[get_dispositivos_use_case] = lambda: use_case
    app.dependency_overrides[resolver_planta_permitida] = lambda planta_id=None: planta_id
    client = TestClient(app)

    respuesta = client.get("/api/v1/dispositivos")

    assert respuesta.status_code == 200
    assert respuesta.json() == []
    use_case.listar_dispositivos.assert_not_called()


def test_superadmin_lista_todas_las_organizaciones() -> None:
    use_case = MagicMock()
    use_case.listar_dispositivos.return_value = []
    app = create_app()
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u-sa", "rol": "superadmin"}
    app.dependency_overrides[get_dispositivos_use_case] = lambda: use_case
    app.dependency_overrides[resolver_planta_permitida] = lambda planta_id=None: planta_id
    client = TestClient(app)

    respuesta = client.get("/api/v1/dispositivos")

    assert respuesta.status_code == 200
    assert use_case.listar_dispositivos.call_args.kwargs["organizacion_id"] is None


def test_acceso_global_por_defecto_es_solo_superadmin() -> None:
    globales = roles_de_acceso_global("")
    assert "superadmin" in globales
    assert "operador" not in globales


@pytest.fixture
def settings_produccion() -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="production",
        DEBUG=False,
        AUTH_REQUIRED=True,
        API_SECRET_KEY=secrets.token_urlsafe(32),
        DB_PASSWORD="contrasena-de-prueba-larga",
        CORS_ORIGINS="https://app.example.test",
    )


def test_produccion_no_tiene_rutas_de_invitado(settings_produccion: Settings) -> None:
    app = create_app(settings_produccion)
    rutas = [getattr(r, "path", "") for r in app.routes]
    sospechosas = [p for p in rutas if "guest" in p.lower() or "invitado" in p.lower()]
    assert sospechosas == []


def test_produccion_responde_404_al_login_de_invitado(settings_produccion: Settings) -> None:
    app = create_app(settings_produccion)
    client = TestClient(app, raise_server_exceptions=False)

    respuesta = client.post("/api/v1/auth/guest", json={})

    assert respuesta.status_code == 404


def test_produccion_no_acepta_roles_extra_de_acceso_global(settings_produccion: Settings) -> None:
    assert settings_produccion.ROLES_ACCESO_GLOBAL_EXTRA.strip() == ""
