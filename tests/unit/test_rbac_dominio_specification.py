"""tests/unit/test_rbac_dominio_specification.py — Tests unitarios para RBAC en dominio puro y Specification (#346)."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException

from src.domain.auth.rbac import (
    CATALOGO_PERMISOS,
    PERMISO_ADMIN_GESTIONAR,
    PERMISO_AUDITORIA_LEER,
    PERMISO_COSTOS_LEER,
    PERMISO_DISPOSITIVOS_CALIBRAR,
    PERMISO_OPERACION_ESCRIBIR,
    PERMISO_SGE_ESCRIBIR,
    PERMISO_TELEMETRIA_LEER,
    POLITICA_ADMIN,
    POLITICA_AUDITORIA,
    POLITICA_ESCRITURA,
    POLITICA_ESCRITURA_SGE,
    POLITICA_SUPERADMIN,
    ROLES_VALIDOS,
    ContextoAcceso,
    NoEsRolLecturaRestringida,
    Permiso,
    PermisoInvalidoError,
    RolSeguridad,
    RolSeguridadInvalidoError,
    ScopeIncluye,
    SinClientIdOAuth,
    TienePermiso,
    TieneRol,
    evaluar_acceso,
)
from src.infrastructure.fastapi.dependencies import (
    requiere_rol_auditor_o_superadmin,
    requiere_rol_escritura,
    requiere_rol_superadmin,
)
from src.infrastructure.fastapi.routes.sge_planes_router import _exigir_rol_escritura_sge


class TestPermisoValueObject:
    def test_creacion_y_normalizacion(self) -> None:
        p = Permiso(" Telemetria ", " LEER ")
        assert p.recurso == "telemetria"
        assert p.accion == "leer"
        assert p.codigo == "telemetria:leer"
        assert p == PERMISO_TELEMETRIA_LEER

    def test_desde_codigo_valido(self) -> None:
        p = Permiso.desde_codigo("dispositivos:calibrar")
        assert p == PERMISO_DISPOSITIVOS_CALIBRAR

    @pytest.mark.parametrize("codigo", ["", "sin_separador", "a:b:c", ":leer", "sge:"])
    def test_desde_codigo_invalido_lanza_error(self, codigo: str) -> None:
        with pytest.raises(PermisoInvalidoError):
            Permiso.desde_codigo(codigo)


class TestRolSeguridad:
    def test_roles_vigentes_coinciden_con_matriz(self) -> None:
        assert ROLES_VALIDOS == frozenset({"superadmin", "admin", "operador"})

    def test_superadmin_posee_catalogo_completo(self) -> None:
        rol = RolSeguridad(" SUPERADMIN ")
        assert rol.nombre == "superadmin"
        assert rol.es_superadmin() is True
        assert rol.permisos == CATALOGO_PERMISOS
        assert rol.tiene_permiso(PERMISO_ADMIN_GESTIONAR)
        assert rol.tiene_permiso(PERMISO_AUDITORIA_LEER)

    def test_operador_posee_permisos_operativos_sin_admin(self) -> None:
        rol = RolSeguridad("operador")
        assert rol.es_superadmin() is False
        assert rol.tiene_permiso(PERMISO_TELEMETRIA_LEER)
        assert rol.tiene_permiso(PERMISO_SGE_ESCRIBIR)
        assert rol.tiene_permiso(PERMISO_OPERACION_ESCRIBIR)
        assert not rol.tiene_permiso(PERMISO_ADMIN_GESTIONAR)
        assert not rol.tiene_permiso(PERMISO_AUDITORIA_LEER)
        assert not rol.tiene_permiso(PERMISO_COSTOS_LEER)

    def test_admin_es_operador_mas_costos(self) -> None:
        rol = RolSeguridad("admin")
        assert rol.es_superadmin() is False
        assert rol.permisos - RolSeguridad("operador").permisos == {PERMISO_COSTOS_LEER}
        assert rol.permisos >= RolSeguridad("operador").permisos

    @pytest.mark.parametrize("rol_invalido", ["", "auditor", "AUDITOR_EXTERNO", "invitado"])
    def test_rechaza_roles_retirados_o_inexistentes(self, rol_invalido: str) -> None:
        with pytest.raises(RolSeguridadInvalidoError):
            RolSeguridad(rol_invalido)


class TestSpecificationRBAC:
    def test_composicion_and_or_not(self) -> None:
        spec = (TieneRol(frozenset({"operador"})) | TieneRol(frozenset({"superadmin"}))) & SinClientIdOAuth()
        assert evaluar_acceso({"rol": "operador"}, spec) is True
        assert evaluar_acceso({"rol": "superadmin"}, spec) is True
        assert evaluar_acceso({"rol": "operador", "client_id": "oauth-1"}, spec) is False
        assert evaluar_acceso({"rol": "auditor"}, spec) is False

        spec_no_superadmin = TienePermiso(PERMISO_OPERACION_ESCRIBIR) & ~TieneRol(frozenset({"superadmin"}))
        assert evaluar_acceso({"rol": "operador"}, spec_no_superadmin) is True
        assert evaluar_acceso({"rol": "superadmin"}, spec_no_superadmin) is False

    def test_scope_oauth_pat(self) -> None:
        spec = ScopeIncluye("mcp:write") & NoEsRolLecturaRestringida()
        assert evaluar_acceso({"rol": "operador", "scope": "mcp:read mcp:write"}, spec) is True
        assert evaluar_acceso({"rol": "operador", "scopes": ["mcp:read"]}, spec) is False
        assert evaluar_acceso({"rol": "invitado", "scope": "mcp:write"}, spec) is False

    def test_contexto_desde_claims_tolera_valores_nulos_o_vacios(self) -> None:
        ctx = ContextoAcceso.desde_claims({})
        assert ctx.rol is None
        assert ctx.client_id is None
        assert ctx.scopes == frozenset()

    def test_politicas_estandar_compatibles_con_contratos_vigentes(self) -> None:
        assert evaluar_acceso({"rol": "superadmin"}, POLITICA_SUPERADMIN) is True
        assert evaluar_acceso({"rol": "operador"}, POLITICA_SUPERADMIN) is False
        assert evaluar_acceso({"rol": "superadmin", "client_id": "cli-1"}, POLITICA_ADMIN) is False
        assert evaluar_acceso({"rol": "superadmin"}, POLITICA_AUDITORIA) is True
        assert evaluar_acceso({"rol": "auditor"}, POLITICA_AUDITORIA) is False
        assert evaluar_acceso({"rol": "operador"}, POLITICA_ESCRITURA) is True
        assert evaluar_acceso({"rol": "invitado"}, POLITICA_ESCRITURA) is False
        assert evaluar_acceso({"rol": "invitado"}, POLITICA_ESCRITURA_SGE) is False
        assert evaluar_acceso({"rol": "operador"}, POLITICA_ESCRITURA_SGE) is True

    def test_regresion_1c_politica_escritura_sge_rechaza_oauth_y_pat(self) -> None:
        """Regresión 1c (#269): conectores OAuth M2M y tokens PAT no pueden escribir planes SGE."""
        claims_oauth_m2m = {
            "sub": "client-oauth-1",
            "client_id": "mcp-client-123",
            "scopes": ["telemetry:read"],
        }
        claims_oauth_con_rol = {
            "sub": "client-oauth-2",
            "client_id": "mcp-client-123",
            "rol": "operador",
        }
        claims_pat_solo_lectura = {
            "sub": "user-1",
            "token_type": "pat",
            "scopes": ["telemetry:read"],
        }
        claims_pat_con_rol = {
            "sub": "user-1",
            "token_type": "pat",
            "rol": "operador",
            "scopes": ["telemetry:read"],
        }
        # Los claims que arma `resolver_usuario_pat`: usan `tipo`, no `token_type`.
        claims_pat_reales = {"sub": "user-1", "tipo": "pat", "token_id": "tok-1", "rol": "superadmin"}
        claims_pat_por_id = {
            "sub": "user-1",
            "pat_id": "pat-123",
            "rol": "admin",
        }

        assert evaluar_acceso(claims_oauth_m2m, POLITICA_ESCRITURA_SGE) is False
        assert evaluar_acceso(claims_oauth_con_rol, POLITICA_ESCRITURA_SGE) is False
        assert evaluar_acceso(claims_pat_solo_lectura, POLITICA_ESCRITURA_SGE) is False
        assert evaluar_acceso(claims_pat_con_rol, POLITICA_ESCRITURA_SGE) is False
        assert evaluar_acceso(claims_pat_por_id, POLITICA_ESCRITURA_SGE) is False
        assert evaluar_acceso(claims_pat_reales, POLITICA_ESCRITURA_SGE) is False

        # Usuarios humanos con rol permitido siguen aceptados
        for rol in ("operador", "admin", "superadmin"):
            assert evaluar_acceso({"sub": "usr-1", "rol": rol}, POLITICA_ESCRITURA_SGE) is True
        for rol_no_permitido in ("invitado", "auditor", "rol_nuevo", "visitante"):
            assert evaluar_acceso({"sub": "usr-2", "rol": rol_no_permitido}, POLITICA_ESCRITURA_SGE) is False


class TestFastAPIGuardsRBAC:
    def test_guards_superadmin_admin_auditoria(self) -> None:
        claims_super = {"sub": "1", "rol": "superadmin"}
        assert requiere_rol_superadmin(claims_super) == claims_super
        assert requiere_rol_auditor_o_superadmin(claims_super) == claims_super

        for guard in (requiere_rol_superadmin, requiere_rol_auditor_o_superadmin):
            with pytest.raises(HTTPException) as exc_op:
                guard({"sub": "2", "rol": "operador"})
            assert exc_op.value.status_code == 403

            with pytest.raises(HTTPException) as exc_oauth:
                guard({"sub": "1", "rol": "superadmin", "client_id": "m2m"})
            assert exc_oauth.value.status_code == 403

    def test_guard_escritura(self) -> None:
        assert requiere_rol_escritura({"rol": "operador"}) == {"rol": "operador"}
        assert requiere_rol_escritura({"rol": "superadmin"}) == {"rol": "superadmin"}

        with pytest.raises(HTTPException) as exc:
            requiere_rol_escritura({"rol": "auditor"})
        assert exc.value.status_code == 403

    def test_guard_escritura_sge(self) -> None:
        with patch("src.infrastructure.fastapi.routes.sge_planes_router.get_settings") as mock_settings:
            mock_settings.return_value.AUTH_REQUIRED = True
            assert _exigir_rol_escritura_sge({"rol": "operador"}) == {"rol": "operador"}
            with pytest.raises(HTTPException) as exc:
                _exigir_rol_escritura_sge({"rol": "invitado"})
            assert exc.value.status_code == 403
            assert exc.value.detail == "permiso_insuficiente"
