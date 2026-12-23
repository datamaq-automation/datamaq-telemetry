"""src/domain/auth/rbac.py — RBAC en dominio puro: Permiso, RolSeguridad y patrón Specification (#346)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from src.domain.auth.exceptions import DominioAuthException


class PermisoInvalidoError(DominioAuthException):
    """Lanzada cuando un permiso tiene recurso o acción vacíos o malformados."""


class RolSeguridadInvalidoError(DominioAuthException):
    """Lanzada cuando se intenta construir un rol fuera del catálogo vigente."""


ROLES_VALIDOS: frozenset[str] = frozenset({"superadmin", "admin", "operador"})
ROLES_LECTURA_RESTRINGIDA: frozenset[str] = frozenset({"invitado", "invitado_global"})


@dataclass(frozen=True)
class Permiso:
    """Value Object inmutable que representa una capacidad recurso:acción."""

    recurso: str
    accion: str

    def __post_init__(self) -> None:
        recurso_norm = self.recurso.strip().lower()
        accion_norm = self.accion.strip().lower()
        if not recurso_norm or not accion_norm:
            raise PermisoInvalidoError("El recurso y la acción del permiso no pueden estar vacíos.")
        if ":" in recurso_norm or ":" in accion_norm:
            raise PermisoInvalidoError("El recurso y la acción del permiso no pueden contener ':'.")
        object.__setattr__(self, "recurso", recurso_norm)
        object.__setattr__(self, "accion", accion_norm)

    @property
    def codigo(self) -> str:
        return f"{self.recurso}:{self.accion}"

    @classmethod
    def desde_codigo(cls, codigo: str) -> Permiso:
        partes = codigo.split(":")
        if len(partes) != 2:
            raise PermisoInvalidoError(f"Formato de permiso inválido: '{codigo}'. Esperado 'recurso:accion'.")
        return cls(recurso=partes[0], accion=partes[1])


PERMISO_TELEMETRIA_LEER = Permiso("telemetria", "leer")
PERMISO_DISPOSITIVOS_LEER = Permiso("dispositivos", "leer")
PERMISO_DISPOSITIVOS_CALIBRAR = Permiso("dispositivos", "calibrar")
PERMISO_SGE_LEER = Permiso("sge", "leer")
PERMISO_SGE_ESCRIBIR = Permiso("sge", "escribir")
PERMISO_OPERACION_ESCRIBIR = Permiso("operacion", "escribir")
PERMISO_AUDITORIA_LEER = Permiso("auditoria", "leer")
PERMISO_COSTOS_LEER = Permiso("costos", "leer")
PERMISO_ADMIN_GESTIONAR = Permiso("admin", "gestionar")

CATALOGO_PERMISOS: frozenset[Permiso] = frozenset(
    {
        PERMISO_TELEMETRIA_LEER,
        PERMISO_DISPOSITIVOS_LEER,
        PERMISO_DISPOSITIVOS_CALIBRAR,
        PERMISO_SGE_LEER,
        PERMISO_SGE_ESCRIBIR,
        PERMISO_OPERACION_ESCRIBIR,
        PERMISO_AUDITORIA_LEER,
        PERMISO_COSTOS_LEER,
        PERMISO_ADMIN_GESTIONAR,
    }
)

_PERMISOS_OPERADOR: frozenset[Permiso] = frozenset(
    {
        PERMISO_TELEMETRIA_LEER,
        PERMISO_DISPOSITIVOS_LEER,
        PERMISO_DISPOSITIVOS_CALIBRAR,
        PERMISO_SGE_LEER,
        PERMISO_SGE_ESCRIBIR,
        PERMISO_OPERACION_ESCRIBIR,
    }
)

# `admin` es el gerente o dueño del cliente: lo mismo que el operador más los costos, dentro de su organización y sus
# plantas (decisión 2026-12-23). No administra la plataforma: `admin:gestionar` sigue siendo solo de superadmin.
PERMISOS_POR_ROL: dict[str, frozenset[Permiso]] = {
    "admin": _PERMISOS_OPERADOR | {PERMISO_COSTOS_LEER},
    "operador": _PERMISOS_OPERADOR,
    "superadmin": CATALOGO_PERMISOS,
}


@dataclass(frozen=True)
class RolSeguridad:
    """Value Object inmutable para los roles vigentes de DataMaq."""

    nombre: str

    def __post_init__(self) -> None:
        nombre_norm = self.nombre.strip().lower()
        if nombre_norm not in ROLES_VALIDOS:
            raise RolSeguridadInvalidoError(
                f"Rol de seguridad inválido: '{self.nombre}'. Vigentes: {sorted(ROLES_VALIDOS)}"
            )
        object.__setattr__(self, "nombre", nombre_norm)

    @property
    def permisos(self) -> frozenset[Permiso]:
        return PERMISOS_POR_ROL[self.nombre]

    def tiene_permiso(self, permiso: Permiso) -> bool:
        return permiso in self.permisos

    def es_superadmin(self) -> bool:
        return self.nombre == "superadmin"


@dataclass(frozen=True)
class ContextoAcceso:
    """Snapshot inmutable de identidad y scopes extraídos de los claims."""

    rol: str | None
    client_id: str | None = None
    scopes: frozenset[str] = frozenset()
    es_pat: bool = False

    @classmethod
    def desde_claims(cls, claims: Mapping[str, Any]) -> ContextoAcceso:
        rol_raw = claims.get("rol")
        rol = rol_raw.strip().lower() if isinstance(rol_raw, str) and rol_raw.strip() else None

        client_raw = claims.get("client_id")
        client_id = str(client_raw) if client_raw is not None else None

        scopes_raw = claims.get("scopes") if "scopes" in claims else claims.get("scope")
        scopes = _normalizar_scopes(scopes_raw)

        # `tipo` es el claim que emite `resolver_usuario_pat`; los otros dos se conservan por compatibilidad.
        tipos_token = {str(claims.get(clave, "")).strip().lower() for clave in ("tipo", "token_type")}
        es_pat = "pat" in tipos_token or claims.get("pat_id") is not None
        return cls(rol=rol, client_id=client_id, scopes=scopes, es_pat=es_pat)


def _normalizar_scopes(scopes_raw: Any) -> frozenset[str]:
    if isinstance(scopes_raw, str):
        return frozenset(parte for parte in scopes_raw.split() if parte)
    if isinstance(scopes_raw, (list, tuple, set, frozenset)):
        return frozenset(str(item).strip() for item in scopes_raw if str(item).strip())
    return frozenset()


class EspecificacionAcceso(ABC):
    """Contrato base del patrón Specification para políticas RBAC combinables."""

    @abstractmethod
    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        """Evalúa si el contexto satisface la especificación."""

    def __and__(self, otra: EspecificacionAcceso) -> EspecificacionAcceso:
        return _AndEspecificacion(self, otra)

    def __or__(self, otra: EspecificacionAcceso) -> EspecificacionAcceso:
        return _OrEspecificacion(self, otra)

    def __invert__(self) -> EspecificacionAcceso:
        return _NotEspecificacion(self)


@dataclass(frozen=True)
class _AndEspecificacion(EspecificacionAcceso):
    izquierda: EspecificacionAcceso
    derecha: EspecificacionAcceso

    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        return self.izquierda.es_satisfecha_por(contexto) and self.derecha.es_satisfecha_por(contexto)


@dataclass(frozen=True)
class _OrEspecificacion(EspecificacionAcceso):
    izquierda: EspecificacionAcceso
    derecha: EspecificacionAcceso

    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        return self.izquierda.es_satisfecha_por(contexto) or self.derecha.es_satisfecha_por(contexto)


@dataclass(frozen=True)
class _NotEspecificacion(EspecificacionAcceso):
    interna: EspecificacionAcceso

    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        return not self.interna.es_satisfecha_por(contexto)


@dataclass(frozen=True)
class TieneRol(EspecificacionAcceso):
    """Exige que el contexto posea uno de los roles vigentes indicados."""

    roles: frozenset[str]

    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        if contexto.rol is None or contexto.rol not in ROLES_VALIDOS:
            return False
        return contexto.rol in self.roles


@dataclass(frozen=True)
class TienePermiso(EspecificacionAcceso):
    """Exige que el rol vigente del contexto otorgue el permiso indicado."""

    permiso: Permiso

    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        if contexto.rol is None or contexto.rol not in ROLES_VALIDOS:
            return False
        return RolSeguridad(contexto.rol).tiene_permiso(self.permiso)


@dataclass(frozen=True)
class SinClientIdOAuth(EspecificacionAcceso):
    """Exige que la sesión no provenga de un cliente OAuth M2M (`client_id` ausente)."""

    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        return contexto.client_id is None


@dataclass(frozen=True)
class SinTokenPAT(EspecificacionAcceso):
    """Exige que la sesión no provenga de un Personal Access Token (PAT)."""

    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        return not contexto.es_pat


@dataclass(frozen=True)
class ScopeIncluye(EspecificacionAcceso):
    """Exige que el contexto incluya el scope OAuth/PAT indicado."""

    scope: str

    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        return self.scope in contexto.scopes


@dataclass(frozen=True)
class NoEsRolLecturaRestringida(EspecificacionAcceso):
    """Rechaza explícitamente roles de solo lectura restringida (p. ej. invitado)."""

    roles_restringidos: frozenset[str] = ROLES_LECTURA_RESTRINGIDA

    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        if contexto.rol is None:
            return True
        return contexto.rol not in self.roles_restringidos


ROLES_ESCRITURA_SGE_PERMITIDOS: frozenset[str] = frozenset({"operador", "admin", "superadmin"})


@dataclass(frozen=True)
class TieneRolPermitidoSGE(EspecificacionAcceso):
    """Exige un rol explícito incluido en la lista blanca de escritura SGE."""

    roles_permitidos: frozenset[str] = ROLES_ESCRITURA_SGE_PERMITIDOS

    def es_satisfecha_por(self, contexto: ContextoAcceso) -> bool:
        if contexto.rol is None:
            return False
        return contexto.rol in self.roles_permitidos


POLITICA_SUPERADMIN: EspecificacionAcceso = SinClientIdOAuth() & TieneRol(frozenset({"superadmin"}))
POLITICA_ADMIN: EspecificacionAcceso = SinClientIdOAuth() & TienePermiso(PERMISO_ADMIN_GESTIONAR)
POLITICA_AUDITORIA: EspecificacionAcceso = SinClientIdOAuth() & TienePermiso(PERMISO_AUDITORIA_LEER)
# Sin `SinClientIdOAuth`: es lectura, y por OAuth o PAT vale el rol del usuario.
POLITICA_COSTOS: EspecificacionAcceso = TienePermiso(PERMISO_COSTOS_LEER)
POLITICA_ESCRITURA: EspecificacionAcceso = SinClientIdOAuth() & TienePermiso(PERMISO_OPERACION_ESCRIBIR)
POLITICA_REGISTROS_SGC: EspecificacionAcceso = POLITICA_SUPERADMIN & SinTokenPAT()
# Alta de casos de asistencia (#321): cualquier rol, con sesión propia.
POLITICA_SESION_PROPIA: EspecificacionAcceso = SinClientIdOAuth() & SinTokenPAT()
POLITICA_ESCRITURA_SGE: EspecificacionAcceso = SinClientIdOAuth() & SinTokenPAT() & TieneRolPermitidoSGE()


def evaluar_acceso(claims: Mapping[str, Any], especificacion: EspecificacionAcceso) -> bool:
    """Evalúa un diccionario de claims JWT/PAT/OAuth contra una EspecificacionAcceso."""
    return especificacion.es_satisfecha_por(ContextoAcceso.desde_claims(claims))
