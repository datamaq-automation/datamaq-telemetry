"""tests/unit/test_tokens_mcp_router.py — Pruebas de integración de endpoints para tokens PAT de MCP."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.application.dtos.tokens_mcp_dtos import CrearTokenMcpRequestDTO
from src.application.use_cases.tokens_mcp.crear_token_mcp import CrearTokenMcpUseCase
from src.domain.auth.entities import TokenAccesoPersonal, UsuarioAuth
from src.domain.auth.ports import RepositorioTokensMcpPort, RepositorioUsuariosPort
from src.infrastructure.fastapi.dependencies import (
    get_tokens_mcp_repository,
    get_usuario_actual,
    get_usuarios_repository,
)
from src.infrastructure.fastapi.routes.tokens_mcp_router import router


class InMemoryTokensRepo(RepositorioTokensMcpPort):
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


class InMemoryUsersRepo(RepositorioUsuariosPort):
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


@pytest.fixture()
def tokens_repo() -> InMemoryTokensRepo:
    return InMemoryTokensRepo()


@pytest.fixture()
def users_repo() -> InMemoryUsersRepo:
    repo = InMemoryUsersRepo()
    repo.guardar(
        UsuarioAuth(
            id="user-123",
            usuario="operador@datamaq.com",
            hash_contrasena="hash",
            rol="operador",
            organizacion_id="org-1",
            esta_activo=True,
        )
    )
    return repo


@pytest.fixture()
def test_app(tokens_repo: InMemoryTokensRepo, users_repo: InMemoryUsersRepo) -> FastAPI:
    app = FastAPI()
    app.include_router(router)

    app.dependency_overrides[get_tokens_mcp_repository] = lambda: tokens_repo
    app.dependency_overrides[get_usuarios_repository] = lambda: users_repo
    app.dependency_overrides[get_usuario_actual] = lambda: {
        "sub": "user-123",
        "usuario": "operador@datamaq.com",
        "rol": "operador",
        "org": "org-1",
    }
    return app


def test_flujo_completo_endpoints_tokens_mcp(test_app: FastAPI, tokens_repo: InMemoryTokensRepo) -> None:
    client = TestClient(test_app)

    # 1. Listar inicialmente vacío
    resp_listar = client.get("/api/v1/auth/tokens-mcp")
    assert resp_listar.status_code == 200
    assert resp_listar.json() == []

    # 2. Crear nuevo token
    payload = {"nombre": "Claude Desktop Planta"}
    resp_crear = client.post("/api/v1/auth/tokens-mcp", json=payload)
    assert resp_crear.status_code == 201
    data_crear = resp_crear.json()
    assert data_crear["nombre"] == "Claude Desktop Planta"
    assert "token_secreto" in data_crear
    assert data_crear["token_secreto"].startswith("dmk_live_")
    assert "expira_en" in data_crear
    assert data_crear["expira_en"] is not None
    token_id = data_crear["id"]

    # 3. Listar ahora contiene el token sin exponer el secreto
    resp_listar_2 = client.get("/api/v1/auth/tokens-mcp")
    assert resp_listar_2.status_code == 200
    items = resp_listar_2.json()
    assert len(items) == 1
    assert items[0]["id"] == token_id
    assert items[0]["nombre"] == "Claude Desktop Planta"
    assert "token_secreto" not in items[0]

    # 4. Revocar token existente
    resp_revocar = client.delete(f"/api/v1/auth/tokens-mcp/{token_id}")
    assert resp_revocar.status_code == 200
    assert resp_revocar.json()["exito"] is True

    # 5. Listar nuevamente vacío tras revocación
    resp_listar_3 = client.get("/api/v1/auth/tokens-mcp")
    assert resp_listar_3.status_code == 200
    assert resp_listar_3.json() == []

    # 6. Revocar token no existente da 404
    resp_revocar_404 = client.delete("/api/v1/auth/tokens-mcp/no-existe")
    assert resp_revocar_404.status_code == 404


def test_revocar_token_ajeno_da_403(test_app: FastAPI, tokens_repo: InMemoryTokensRepo) -> None:
    client = TestClient(test_app)
    # Token perteneciente a otro usuario
    creador = CrearTokenMcpUseCase(tokens_repo)
    token_ajeno = creador.ejecutar(
        usuario_id="otro-usuario-999",
        dto=CrearTokenMcpRequestDTO(nombre="Token Ajeno"),
    )

    resp = client.delete(f"/api/v1/auth/tokens-mcp/{token_ajeno.id}")
    assert resp.status_code == 403


def test_autenticacion_dual_con_pat_en_get_usuario_actual(
    tokens_repo: InMemoryTokensRepo, users_repo: InMemoryUsersRepo
) -> None:
    # Test real de get_usuario_actual sin override
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_tokens_mcp_repository] = lambda: tokens_repo
    app.dependency_overrides[get_usuarios_repository] = lambda: users_repo

    client = TestClient(app)

    # Creamos un token PAT para user-123
    creador = CrearTokenMcpUseCase(tokens_repo)
    tok = creador.ejecutar(
        usuario_id="user-123",
        dto=CrearTokenMcpRequestDTO(nombre="Conector PAT"),
    )

    # 1. Petición autenticada vía Bearer dmk_live_...
    headers = {"Authorization": f"Bearer {tok.token_secreto}"}
    resp = client.get("/api/v1/auth/tokens-mcp", headers=headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    # 2. Petición con Bearer dmk_live_ inexistente -> 401
    bad_headers = {"Authorization": "Bearer dmk_live_token_invalido_1234567890123456"}
    resp_bad = client.get("/api/v1/auth/tokens-mcp", headers=bad_headers)
    assert resp_bad.status_code == 401

    # 3. Petición con token revocado -> 401
    tok_entidad = tokens_repo.obtener_por_id(tok.id)
    assert tok_entidad is not None
    tok_entidad.revocar()
    resp_revocado = client.get("/api/v1/auth/tokens-mcp", headers=headers)
    assert resp_revocado.status_code == 401


def test_crear_token_mcp_validacion_dias_vigencia(test_app: FastAPI) -> None:
    client = TestClient(test_app)
    # Válido con días personalizados dentro del rango (Control A.8.24)
    resp_ok = client.post("/api/v1/auth/tokens-mcp", json={"nombre": "Token 30d", "dias_vigencia": 30})
    assert resp_ok.status_code == 201

    # Inválido por exceder 180 días (Control A.8.24) -> 422
    resp_bad = client.post("/api/v1/auth/tokens-mcp", json={"nombre": "Token Excesivo", "dias_vigencia": 181})
    assert resp_bad.status_code == 422

    # Inválido por 0 días -> 422
    resp_zero = client.post("/api/v1/auth/tokens-mcp", json={"nombre": "Token Cero", "dias_vigencia": 0})
    assert resp_zero.status_code == 422
