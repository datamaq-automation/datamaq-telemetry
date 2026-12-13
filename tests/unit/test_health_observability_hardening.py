"""tests/unit/test_health_observability_hardening.py — Tests de hardening de observabilidad y ACLs MQTT (#409)."""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from src.domain.auth.entities import TokenAccesoPersonal, UsuarioAuth
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.dependencies import get_tokens_mcp_repository, get_usuarios_repository
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import Settings, get_settings

URL_CODIGO = "https://github.com/datamaq-automation/datamaq-telemetry"


def _crear_token_usuario(settings: Settings, rol: str = "operador") -> str:
    token_service = JwtTokenService(settings.API_SECRET_KEY)
    expira = datetime.now(timezone.utc) + timedelta(hours=1)
    return token_service.generar(
        usuario_id="usr-obs-test",
        usuario="operador_obs",
        expira_en=expira,
        rol=rol,
        organizacion_id="org-test",
    )


class TestHealthBuildObservabilityHardening:
    def test_peticion_anonima_no_expone_commit_ni_rama(self, tmp_path: Path):
        """Petición anónima a /health/build expone únicamente versión y status (sin commit ni rama)."""
        build_file = tmp_path / "build_info.json"
        build_file.write_text(json.dumps({"commit": "3ab7276", "rama": "main"}), encoding="utf-8")

        test_settings = Settings(BUILD_INFO_PATH=str(build_file), OBSERVABILITY_TOKEN="secreto-obs-12345")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        client = TestClient(app)

        response = client.get("/health/build")
        assert response.status_code == 200
        data = response.json()
        assert data["version"] == "1.0.0"
        assert data["status"] == "ok"
        assert "commit" not in data
        assert "rama" not in data

    def test_peticion_con_jwt_valido_expone_commit_y_rama(self, tmp_path: Path):
        """Petición con JWT válido a /health/build expone commit y rama completos."""
        build_file = tmp_path / "build_info.json"
        build_file.write_text(json.dumps({"commit": "3ab7276", "rama": "main"}), encoding="utf-8")

        test_settings = Settings(BUILD_INFO_PATH=str(build_file), OBSERVABILITY_TOKEN="secreto-obs-12345")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        client = TestClient(app)

        token = _crear_token_usuario(test_settings)
        response = client.get("/health/build", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        data = response.json()
        assert data["version"] == "1.0.0"
        assert data["status"] == "ok"
        assert data["commit"] == "3ab7276"
        assert data["rama"] == "main"

    def test_peticion_con_x_observability_token_valido_expone_commit(self, tmp_path: Path):
        """Petición con header X-Observability-Token válido expone commit y rama."""
        build_file = tmp_path / "build_info.json"
        build_file.write_text(json.dumps({"commit": "abcdef1", "rama": "develop"}), encoding="utf-8")

        test_settings = Settings(BUILD_INFO_PATH=str(build_file), OBSERVABILITY_TOKEN="secreto-obs-12345")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        client = TestClient(app)

        response = client.get("/health/build", headers={"X-Observability-Token": "secreto-obs-12345"})
        assert response.status_code == 200
        data = response.json()
        assert data["commit"] == "abcdef1"
        assert data["rama"] == "develop"

    def test_peticion_con_x_observability_token_invalido_no_expone_commit(self, tmp_path: Path):
        """Petición con token de observabilidad incorrecto se degrada a respuesta pública anónima."""
        build_file = tmp_path / "build_info.json"
        build_file.write_text(json.dumps({"commit": "abcdef1", "rama": "develop"}), encoding="utf-8")

        test_settings = Settings(BUILD_INFO_PATH=str(build_file), OBSERVABILITY_TOKEN="secreto-obs-12345")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        client = TestClient(app)

        response = client.get("/health/build", headers={"X-Observability-Token": "token-falso"})
        assert response.status_code == 200
        data = response.json()
        assert "commit" not in data


class TestHealthReadyObservabilityHardening:
    @patch("src.infrastructure.fastapi.routes.system_router._verificar_estado_mcp", return_value=True)
    @patch("src.infrastructure.fastapi.routes.system_router._validar_datamaq_data", return_value={"valido": True})
    @patch(
        "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones",
        return_value={"sincronizado": True},
    )
    @patch("src.infrastructure.fastapi.routes.system_router.verificar_conexion_db", return_value=True)
    @patch("src.infrastructure.fastapi.routes.system_router.get_mqtt_listener")
    def test_peticion_anonima_a_health_ready_oculta_commit_y_diagnosticos(
        self, mock_mqtt, mock_db, mock_migr, mock_data, mock_mcp
    ):
        """Petición anónima a /health/ready solo expone status y version semántica."""
        mock_mqtt.return_value = MagicMock(esta_conectado=lambda: True)

        test_settings = Settings(OBSERVABILITY_TOKEN="obs-token-xyz")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        client = TestClient(app)

        response = client.get("/health/ready")
        assert response.status_code == 200
        data = response.json()
        assert data == {"status": "ready", "version": "1.0.0"}
        assert "commit" not in data
        assert "database_conectada" not in data
        assert "migraciones" not in data

    @patch(
        "src.infrastructure.fastapi.routes.system_router._leer_build_info",
        return_value={"commit": "fedcba9", "rama": "main"},
    )
    @patch("src.infrastructure.fastapi.routes.system_router._verificar_estado_mcp", return_value=True)
    @patch("src.infrastructure.fastapi.routes.system_router._validar_datamaq_data", return_value={"valido": True})
    @patch(
        "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones",
        return_value={"sincronizado": True},
    )
    @patch("src.infrastructure.fastapi.routes.system_router.verificar_conexion_db", return_value=True)
    @patch("src.infrastructure.fastapi.routes.system_router.get_mqtt_listener")
    def test_peticion_autorizada_con_x_observability_token_expone_payload_completo(
        self, mock_mqtt, mock_db, mock_migr, mock_data, mock_mcp, mock_build
    ):
        """Petición autorizada con X-Observability-Token a /health/ready expone diagnóstico completo y commit."""
        mock_mqtt.return_value = MagicMock(esta_conectado=lambda: True)

        test_settings = Settings(OBSERVABILITY_TOKEN="obs-token-xyz")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        client = TestClient(app)

        response = client.get("/health/ready", headers={"X-Observability-Token": "obs-token-xyz"})
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ready"
        assert data["version"] == "1.0.0"
        assert data["commit"] == "fedcba9"
        assert data["database_conectada"] is True
        assert data["migraciones"]["sincronizado"] is True


class TestMosquittoAclConfiguration:
    def test_archivo_mosquitto_acl_existe_y_restringe_privilegios(self):
        """El archivo deploy/mosquitto/mosquitto.acl declara mínimo privilegio para IoT y worker."""
        raiz = Path(__file__).resolve().parents[2]
        acl_path = raiz / "deploy" / "mosquitto" / "mosquitto.acl"
        assert acl_path.exists(), f"No existe {acl_path}"

        contenido = acl_path.read_text(encoding="utf-8")
        # Worker tiene acceso amplio
        assert "user datamaq_worker" in contenido
        assert "topic readwrite telemetria/#" in contenido

        # Medidores IoT solo publican en su propio topic usando comodín %u
        assert "pattern write telemetria/+/%u/#" in contenido or "pattern write telemetria/%u/#" in contenido
        # No debe haber permisos de lectura globales para usuarios anónimos ni clientes genéricos
        assert "topic read telemetria/#" not in contenido

    def test_mosquitto_conf_incluye_directiva_acl(self):
        """deploy/mosquitto/mosquitto.conf incluye la directiva acl_file."""
        raiz = Path(__file__).resolve().parents[2]
        conf_path = raiz / "deploy" / "mosquitto" / "mosquitto.conf"
        assert conf_path.exists(), f"No existe {conf_path}"

        contenido = conf_path.read_text(encoding="utf-8")
        assert "acl_file /mosquitto/config/mosquitto.acl" in contenido


class _FakeTokensRepo:
    def __init__(self, tokens: dict[str, TokenAccesoPersonal] | None = None) -> None:
        self._tokens = tokens or {}

    def buscar_por_prefijo_y_hash(self, prefijo: str, token_hash: str) -> TokenAccesoPersonal | None:
        for token in self._tokens.values():
            if token.prefijo == prefijo and token.token_hash == token_hash:
                return token
        return None

    def actualizar(self, token: TokenAccesoPersonal) -> TokenAccesoPersonal:
        self._tokens[token.id] = token
        return token


class _FakeUsersRepo:
    def __init__(self, usuarios: dict[str, UsuarioAuth] | None = None) -> None:
        self._usuarios = usuarios or {}

    def obtener_por_id(self, usuario_id: str) -> UsuarioAuth | None:
        return self._usuarios.get(usuario_id)


def _crear_pat_y_repos(
    *,
    revocado: bool = False,
    scope: str = "mcp:read",
    usuario_activo: bool = True,
) -> tuple[str, _FakeTokensRepo, _FakeUsersRepo]:
    secreto = "dmk_live_test_secret_token_560"
    prefijo = secreto[:16]
    token_hash = hashlib.sha256(secreto.encode("utf-8")).hexdigest()
    ahora = datetime.now(timezone.utc)
    pat = TokenAccesoPersonal(
        id="pat-560",
        usuario_id="usr-560",
        nombre="Token Observador",
        prefijo=prefijo,
        token_hash=token_hash,
        scope=scope,
        expira_en=ahora + timedelta(days=7),
        revocado_en=ahora - timedelta(minutes=5) if revocado else None,
    )
    usuario = UsuarioAuth(
        id="usr-560",
        usuario="observador@datamaq.com",
        hash_contrasena="hash",
        rol="operador",
        organizacion_id="org-1",
        esta_activo=usuario_activo,
    )
    return secreto, _FakeTokensRepo({pat.id: pat}), _FakeUsersRepo({usuario.id: usuario})


class TestHealthObservabilityPatValidation:
    def test_pat_inventado_con_prefijo_dmk_live_no_expone_detalles(self, tmp_path: Path):
        """Un string inventado con prefijo dmk_live_ falla cerrado y devuelve payload anónimo (#560)."""
        build_file = tmp_path / "build_info.json"
        build_file.write_text(json.dumps({"commit": "3ab7276", "rama": "develop"}), encoding="utf-8")

        test_settings = Settings(BUILD_INFO_PATH=str(build_file), OBSERVABILITY_TOKEN="obs-secret")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        app.dependency_overrides[get_tokens_mcp_repository] = lambda: _FakeTokensRepo()
        app.dependency_overrides[get_usuarios_repository] = lambda: _FakeUsersRepo()
        client = TestClient(app)

        response = client.get("/health/build", headers={"Authorization": "Bearer dmk_live_inventado_falso_123"})
        assert response.status_code == 200
        data = response.json()
        assert data == {"version": "1.0.0", "status": "ok", "codigo_fuente": URL_CODIGO}
        assert "commit" not in data
        assert "rama" not in data

    def test_pat_revocado_no_expone_detalles(self, tmp_path: Path):
        """Un PAT revocado falla cerrado sin lanzar 401/500 y devuelve payload anónimo (#560)."""
        build_file = tmp_path / "build_info.json"
        build_file.write_text(json.dumps({"commit": "3ab7276", "rama": "develop"}), encoding="utf-8")
        secreto, repo_tokens, repo_usuarios = _crear_pat_y_repos(revocado=True)

        test_settings = Settings(BUILD_INFO_PATH=str(build_file), OBSERVABILITY_TOKEN="obs-secret")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        app.dependency_overrides[get_tokens_mcp_repository] = lambda: repo_tokens
        app.dependency_overrides[get_usuarios_repository] = lambda: repo_usuarios
        client = TestClient(app)

        response = client.get("/health/build", headers={"Authorization": f"Bearer {secreto}"})
        assert response.status_code == 200
        data = response.json()
        assert "commit" not in data
        assert "rama" not in data

    def test_pat_sin_scope_no_expone_detalles(self, tmp_path: Path):
        """Un PAT sin permisos/scope falla cerrado y devuelve payload anónimo (#560)."""
        build_file = tmp_path / "build_info.json"
        build_file.write_text(json.dumps({"commit": "3ab7276", "rama": "develop"}), encoding="utf-8")
        secreto, repo_tokens, repo_usuarios = _crear_pat_y_repos(scope="")

        test_settings = Settings(BUILD_INFO_PATH=str(build_file), OBSERVABILITY_TOKEN="obs-secret")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        app.dependency_overrides[get_tokens_mcp_repository] = lambda: repo_tokens
        app.dependency_overrides[get_usuarios_repository] = lambda: repo_usuarios
        client = TestClient(app)

        response = client.get("/health/build", headers={"Authorization": f"Bearer {secreto}"})
        assert response.status_code == 200
        assert "commit" not in response.json()

    def test_pat_error_en_repositorio_falla_cerrado_sin_500(self, tmp_path: Path):
        """Si falla la consulta a repositorios/BD al validar PAT, responde 200 anónimo (#560)."""
        build_file = tmp_path / "build_info.json"
        build_file.write_text(json.dumps({"commit": "3ab7276", "rama": "develop"}), encoding="utf-8")
        repo_roto = MagicMock()
        repo_roto.buscar_por_prefijo_y_hash.side_effect = RuntimeError("BD caída")

        test_settings = Settings(BUILD_INFO_PATH=str(build_file), OBSERVABILITY_TOKEN="obs-secret")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        app.dependency_overrides[get_tokens_mcp_repository] = lambda: repo_roto
        app.dependency_overrides[get_usuarios_repository] = lambda: _FakeUsersRepo()
        client = TestClient(app)

        response = client.get("/health/build", headers={"Authorization": "Bearer dmk_live_cualquier_cosa"})
        assert response.status_code == 200
        assert "commit" not in response.json()

    @patch(
        "src.infrastructure.fastapi.routes.system_router._leer_build_info",
        return_value={"commit": "fedcba9", "rama": "develop"},
    )
    @patch("src.infrastructure.fastapi.routes.system_router._verificar_estado_mcp", return_value=True)
    @patch("src.infrastructure.fastapi.routes.system_router._validar_datamaq_data", return_value={"valido": True})
    @patch(
        "src.infrastructure.fastapi.routes.system_router.verificar_estado_migraciones",
        return_value={"sincronizado": True},
    )
    @patch("src.infrastructure.fastapi.routes.system_router.verificar_conexion_db", return_value=True)
    @patch("src.infrastructure.fastapi.routes.system_router.get_mqtt_listener")
    def test_pat_valido_con_permisos_expone_detalles_en_health_build_y_ready(
        self, mock_mqtt, mock_db, mock_migr, mock_data, mock_mcp, mock_build, tmp_path: Path
    ):
        """Un PAT válido y vigente con permisos expone commit/rama y diagnóstico completo (#560)."""
        mock_mqtt.return_value = MagicMock(esta_conectado=lambda: True)
        build_file = tmp_path / "build_info.json"
        build_file.write_text(json.dumps({"commit": "fedcba9", "rama": "develop"}), encoding="utf-8")
        secreto, repo_tokens, repo_usuarios = _crear_pat_y_repos()

        test_settings = Settings(BUILD_INFO_PATH=str(build_file), OBSERVABILITY_TOKEN="obs-secret")
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: test_settings
        app.dependency_overrides[get_tokens_mcp_repository] = lambda: repo_tokens
        app.dependency_overrides[get_usuarios_repository] = lambda: repo_usuarios
        client = TestClient(app)

        headers = {"Authorization": f"Bearer {secreto}"}
        res_build = client.get("/health/build", headers=headers)
        assert res_build.status_code == 200
        assert res_build.json()["commit"] == "fedcba9"
        assert res_build.json()["rama"] == "develop"

        res_ready = client.get("/health/ready", headers=headers)
        assert res_ready.status_code == 200
        data_ready = res_ready.json()
        assert data_ready["commit"] == "fedcba9"
        assert data_ready["database_conectada"] is True
        assert data_ready["migraciones"]["sincronizado"] is True
