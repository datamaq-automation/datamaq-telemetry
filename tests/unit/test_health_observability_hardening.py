"""tests/unit/test_health_observability_hardening.py — Tests de hardening de observabilidad y ACLs MQTT (#409)."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import Settings, get_settings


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
