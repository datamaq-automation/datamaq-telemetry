"""tests/unit/test_tokens_mcp_use_cases.py — Pruebas unitarias de casos de uso para Tokens PAT de MCP."""

import pytest

from src.application.dtos.tokens_mcp_dtos import CrearTokenMcpRequestDTO
from src.application.use_cases.tokens_mcp.crear_token_mcp import CrearTokenMcpUseCase
from src.application.use_cases.tokens_mcp.listar_tokens_mcp import ListarTokensMcpUseCase
from src.application.use_cases.tokens_mcp.revocar_token_mcp import RevocarTokenMcpUseCase
from src.application.use_cases.tokens_mcp.validar_token_mcp import ValidarTokenMcpUseCase
from src.domain.auth.entities import TokenAccesoPersonal, UsuarioAuth
from src.domain.auth.exceptions import TokenMcpAccesoDenegadoError, TokenMcpNoEncontradoError
from src.domain.auth.ports import RepositorioTokensMcpPort, RepositorioUsuariosPort


class InMemoryTokensMcpRepository(RepositorioTokensMcpPort):
    def __init__(self) -> None:
        self.tokens: dict[str, TokenAccesoPersonal] = {}

    def guardar(self, token: TokenAccesoPersonal) -> TokenAccesoPersonal:
        self.tokens[token.id] = token
        return token

    def obtener_por_id(self, token_id: str) -> TokenAccesoPersonal | None:
        return self.tokens.get(token_id)

    def buscar_por_prefijo_y_hash(self, prefijo: str, token_hash: str) -> TokenAccesoPersonal | None:
        for t in self.tokens.values():
            if t.prefijo == prefijo and t.token_hash == token_hash:
                return t
        return None

    def listar_por_usuario(self, usuario_id: str) -> list[TokenAccesoPersonal]:
        return [t for t in self.tokens.values() if t.usuario_id == usuario_id]

    def actualizar(self, token: TokenAccesoPersonal) -> TokenAccesoPersonal:
        self.tokens[token.id] = token
        return token


class InMemoryUsuariosRepository(RepositorioUsuariosPort):
    def __init__(self) -> None:
        self.usuarios: dict[str, UsuarioAuth] = {}

    def obtener_por_usuario(self, usuario: str) -> UsuarioAuth | None:
        for u in self.usuarios.values():
            if u.usuario == usuario:
                return u
        return None

    def obtener_por_id(self, usuario_id: str) -> UsuarioAuth | None:
        return self.usuarios.get(usuario_id)

    def guardar(self, usuario: UsuarioAuth) -> UsuarioAuth:
        self.usuarios[usuario.id] = usuario
        return usuario


def test_crear_y_listar_token_mcp() -> None:
    repo = InMemoryTokensMcpRepository()
    crear_uc = CrearTokenMcpUseCase(repo)
    listar_uc = ListarTokensMcpUseCase(repo)

    dto = CrearTokenMcpRequestDTO(nombre="Claude Desktop Oficina")
    resp = crear_uc.ejecutar(usuario_id="usr-1", dto=dto, expira_dias=30)

    assert resp.nombre == "Claude Desktop Oficina"
    assert resp.token_secreto.startswith("dmk_live_")
    assert resp.prefijo == resp.token_secreto[:16]
    assert resp.expira_en is not None
    assert resp.id in repo.tokens

    tokens_usuario = listar_uc.ejecutar("usr-1")
    assert len(tokens_usuario) == 1
    assert tokens_usuario[0].id == resp.id
    assert tokens_usuario[0].prefijo == resp.prefijo
    assert not hasattr(tokens_usuario[0], "token_secreto") or "token_secreto" not in tokens_usuario[0].model_dump()

    # Otro usuario no debe ver el token
    assert len(listar_uc.ejecutar("usr-2")) == 0


def test_revocar_token_mcp() -> None:
    repo = InMemoryTokensMcpRepository()
    crear_uc = CrearTokenMcpUseCase(repo)
    revocar_uc = RevocarTokenMcpUseCase(repo)
    listar_uc = ListarTokensMcpUseCase(repo)

    resp = crear_uc.ejecutar(usuario_id="usr-1", dto=CrearTokenMcpRequestDTO(nombre="Token a Revocar"))
    assert len(listar_uc.ejecutar("usr-1")) == 1

    # Revocación por otro usuario debe fallar
    with pytest.raises(TokenMcpAccesoDenegadoError):
        revocar_uc.ejecutar(token_id=resp.id, usuario_id="usr-2")

    # Revocación de token inexistente
    with pytest.raises(TokenMcpNoEncontradoError):
        revocar_uc.ejecutar(token_id="inexistente", usuario_id="usr-1")

    # Revocación exitosa
    res_revocacion = revocar_uc.ejecutar(token_id=resp.id, usuario_id="usr-1")
    assert res_revocacion.exito is True

    # Ya no aparece en listar
    assert len(listar_uc.ejecutar("usr-1")) == 0
    token_db = repo.obtener_por_id(resp.id)
    assert token_db is not None
    assert token_db.revocado_en is not None


def test_validar_token_mcp_exitoso() -> None:
    repo_tokens = InMemoryTokensMcpRepository()
    repo_usuarios = InMemoryUsuariosRepository()
    usuario = UsuarioAuth(id="usr-1", usuario="operador@datamaq.com", hash_contrasena="hash", esta_activo=True)
    repo_usuarios.guardar(usuario)

    crear_uc = CrearTokenMcpUseCase(repo_tokens)
    validar_uc = ValidarTokenMcpUseCase(repo_tokens, repo_usuarios)

    resp = crear_uc.ejecutar(usuario_id="usr-1", dto=CrearTokenMcpRequestDTO(nombre="Conector IA"))
    resultado = validar_uc.ejecutar(resp.token_secreto)

    assert resultado is not None
    tok, usr = resultado
    assert tok.id == resp.id
    assert usr.id == "usr-1"
    assert tok.ultimo_uso_en is not None


def test_validar_token_mcp_fallas() -> None:
    repo_tokens = InMemoryTokensMcpRepository()
    repo_usuarios = InMemoryUsuariosRepository()
    usuario = UsuarioAuth(id="usr-1", usuario="operador@datamaq.com", hash_contrasena="hash", esta_activo=False)
    repo_usuarios.guardar(usuario)

    crear_uc = CrearTokenMcpUseCase(repo_tokens)
    validar_uc = ValidarTokenMcpUseCase(repo_tokens, repo_usuarios)

    resp = crear_uc.ejecutar(usuario_id="usr-1", dto=CrearTokenMcpRequestDTO(nombre="Conector Inactivo"))

    # Prefijo inválido
    assert validar_uc.ejecutar("invalido_token_123") is None

    # Token con usuario inactivo
    assert validar_uc.ejecutar(resp.token_secreto) is None

    # Activar usuario pero revocar token
    usuario.esta_activo = True
    token_entidad = repo_tokens.obtener_por_id(resp.id)
    assert token_entidad is not None
    token_entidad.revocar()
    assert validar_uc.ejecutar(resp.token_secreto) is None


def test_crear_token_mcp_vigencia_por_defecto_y_limites() -> None:
    repo = InMemoryTokensMcpRepository()
    crear_uc = CrearTokenMcpUseCase(repo)

    # Por defecto 90 días (Control A.8.24)
    dto = CrearTokenMcpRequestDTO(nombre="Default 90 días")
    resp = crear_uc.ejecutar(usuario_id="usr-1", dto=dto)
    dias_calculados = (resp.expira_en - resp.creado_en).days
    assert dias_calculados in (89, 90)

    # Límite máximo 180 días
    dto_max = CrearTokenMcpRequestDTO(nombre="Max 180", dias_vigencia=180)
    resp_max = crear_uc.ejecutar(usuario_id="usr-1", dto=dto_max)
    dias_max = (resp_max.expira_en - resp_max.creado_en).days
    assert dias_max in (179, 180)

    # Fuera de rango debe fallar
    with pytest.raises(ValueError):
        crear_uc.ejecutar(usuario_id="usr-1", dto=dto, expira_dias=0)

    with pytest.raises(ValueError):
        crear_uc.ejecutar(usuario_id="usr-1", dto=dto, expira_dias=181)
