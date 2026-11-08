"""tests/unit/test_permisos_rol.py — Permisos por rol (D-04b): invitado de solo lectura en routers protegidos."""

import pytest
from fastapi import HTTPException

from src.infrastructure.fastapi import dependencies as deps
from src.infrastructure.fastapi.routes import (
    alertas_router,
    disponibilidad_router,
    dispositivos_router,
    oauth_router,
    organizaciones_router,
    planes_router,
)


def _ruta(router, metodo: str, path: str):
    for ruta in router.routes:
        if metodo in ruta.methods and ruta.path == path:
            return ruta
    raise AssertionError(f"No existe {metodo} {path}")


def _dependencias(ruta) -> set:
    return {d.dependency for d in getattr(ruta, "dependencies", [])}


# P1 — requiere_rol_escritura rechaza invitado
def test_requiere_rol_escritura_rechaza_invitado():
    with pytest.raises(HTTPException) as e:
        deps.requiere_rol_escritura({"rol": "invitado"})

    assert e.value.status_code == 403
    assert e.value.detail == "forbidden"


# P2 — requiere_rol_escritura acepta superadmin y operador
def test_requiere_rol_escritura_acepta_superadmin_y_operador():
    assert deps.requiere_rol_escritura({"rol": "superadmin"}) == {"rol": "superadmin"}
    assert deps.requiere_rol_escritura({"rol": "operador"}) == {"rol": "operador"}


# P3 — endpoints de escritura exigen requiere_rol_escritura
def test_endpoints_escritura_exigen_rol_escritura():
    escrituras = [
        (dispositivos_router.router, "POST", "/api/v1/dispositivos"),
        (dispositivos_router.router, "PUT", "/api/v1/dispositivos/{device_id}"),
        (dispositivos_router.router, "PATCH", "/api/v1/dispositivos/{device_id}"),
        (alertas_router.router, "POST", "/api/v1/alertas/{alerta_id}/resolver"),
        (disponibilidad_router.router, "POST", "/api/v1/disponibilidad/maquinas"),
        (disponibilidad_router.router, "PATCH", "/api/v1/disponibilidad/maquinas/{maquina_id}"),
        (disponibilidad_router.router, "POST", "/api/v1/disponibilidad/eventos/{evento_id}/corregir"),
        (disponibilidad_router.router, "POST", "/api/v1/disponibilidad/paradas-programadas"),
    ]
    for router, metodo, path in escrituras:
        ruta = _ruta(router, metodo, path)
        assert deps.requiere_rol_escritura in _dependencias(ruta), f"{metodo} {path} sin requiere_rol_escritura"


# P4 — endpoints de lectura no exigen requiere_rol_escritura
def test_endpoints_lectura_no_exigen_rol_escritura():
    lecturas = [
        (dispositivos_router.router, "GET", "/api/v1/dispositivos"),
        (dispositivos_router.router, "GET", "/api/v1/dispositivos/{device_id}"),
        (organizaciones_router.router, "GET", "/api/v1/organizaciones"),
        (organizaciones_router.router, "GET", "/api/v1/plantas"),
        (planes_router.router, "GET", "/api/v1/planes"),
        (alertas_router.router, "GET", "/api/v1/alertas"),
        (disponibilidad_router.router, "GET", "/api/v1/disponibilidad/maquinas"),
        (disponibilidad_router.router, "GET", "/api/v1/disponibilidad/maquinas/{maquina_id}/eventos"),
    ]
    for router, metodo, path in lecturas:
        ruta = _ruta(router, metodo, path)
        assert deps.requiere_rol_escritura not in _dependencias(ruta), f"{metodo} {path} con requiere_rol_escritura"


# P5 — purge rechaza invitado vía requiere_rol_admin
def test_requiere_rol_admin_rechaza_invitado():
    with pytest.raises(HTTPException) as e:
        deps.requiere_rol_admin({"rol": "invitado"})

    assert e.value.status_code == 403
    assert e.value.detail == "forbidden"


# P6 — POST /planes exige rol superadmin (datamaq#129, datamaq#167)
def test_post_planes_exige_rol_superadmin():
    ruta = _ruta(planes_router.router, "POST", "/api/v1/planes")
    assert deps.requiere_rol_superadmin in _dependencias(ruta)


# P7 — POST /oauth/register exige rol superadmin (datamaq#135)
def test_post_oauth_register_exige_rol_superadmin():
    ruta = _ruta(oauth_router.router, "POST", "/oauth/register")
    assert deps.requiere_rol_superadmin in _dependencias(ruta)

    ruta_alias = _ruta(oauth_router.router, "POST", "/api/v1/oauth/register")
    assert deps.requiere_rol_superadmin in _dependencias(ruta_alias)


# P8 — Tokens OAuth (con client_id) son rechazados en guards de escritura y administración (Issue #134)
def test_token_oauth_superadmin_rechazado_en_escritura_y_administracion():
    claims_oauth_superadmin = {
        "sub": "u-admin",
        "rol": "superadmin",
        "client_id": "claude-ai",
    }
    for guard in (
        deps.requiere_rol_escritura,
        deps.requiere_rol_superadmin,
        deps.requiere_rol_admin,
        deps.requiere_rol_auditor_o_superadmin,
    ):
        with pytest.raises(HTTPException) as e:
            guard(claims_oauth_superadmin)
        assert e.value.status_code == 403
        assert e.value.detail == "forbidden"


def test_token_oauth_operador_rechazado_en_escritura():
    claims_oauth_operador = {
        "sub": "u-operador",
        "rol": "operador",
        "client_id": "claude-ai",
    }
    with pytest.raises(HTTPException) as e:
        deps.requiere_rol_escritura(claims_oauth_operador)
    assert e.value.status_code == 403
    assert e.value.detail == "forbidden"


def test_token_sesion_ordinario_sin_client_id_pasa_exitosamente():
    claims_superadmin = {"sub": "u-admin", "rol": "superadmin"}
    assert deps.requiere_rol_superadmin(claims_superadmin) == claims_superadmin
    assert deps.requiere_rol_admin(claims_superadmin) == claims_superadmin
    assert deps.requiere_rol_auditor_o_superadmin(claims_superadmin) == claims_superadmin
    assert deps.requiere_rol_escritura(claims_superadmin) == claims_superadmin

    claims_operador = {"sub": "u-operador", "rol": "operador"}
    assert deps.requiere_rol_escritura(claims_operador) == claims_operador
