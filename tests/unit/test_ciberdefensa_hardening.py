"""tests/unit/test_ciberdefensa_hardening.py — Verificaciones de ciberdefensa y hardening previo a apertura AGPL."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from src.adapters.gateways.in_memory_variables_proceso_repository import (
    InMemoryVariablesProcesoRepository,
)
from src.application.use_cases.consultar_analitica_planta import ConsultarAnaliticaPlantaUseCase
from src.application.use_cases.registrar_lectura_proceso import RegistrarLecturaProcesoUseCase
from src.application.use_cases.reportar_consumo_periodo import ReportarConsumoPeriodoUseCase
from src.infrastructure.auth.jwt_token_service import JwtTokenService
from src.infrastructure.fastapi.dependencies import get_usuarios_repository
from src.infrastructure.fastapi.device_ownership import verificar_maquina_de_lectura
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.fastapi.routes.analitica_router import (
    get_consultar_analitica_planta_use_case,
    get_reportar_consumo_periodo_use_case,
)
from src.infrastructure.fastapi.routes.produccion_router import (
    get_registrar_lectura_use_case,
    get_variables_proceso_repository,
)
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import Settings, get_settings


def _crear_token(rol: str = "operador", org: str | None = "org-test") -> str:
    settings = get_settings()
    token_service = JwtTokenService(settings.API_SECRET_KEY)
    expira = datetime.now(timezone.utc) + timedelta(hours=1)
    return token_service.generar(
        usuario_id="usr-test",
        usuario="operador_test",
        expira_en=expira,
        rol=rol,
        organizacion_id=org,
    )


class TestSuperficieYFingerprinting:
    def test_api_expose_docs_deshabilitado_por_defecto_en_produccion_y_test(self, monkeypatch):
        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.setenv("API_SECRET_KEY", "un_secreto_super_largo_y_seguro_de_mas_de_32_caracteres_12345!")
        monkeypatch.setenv("DB_PASSWORD", "strong_password_12345")
        s = Settings(_env_file=None)
        assert s.API_EXPOSE_DOCS is False

        monkeypatch.setenv("APP_ENV", "test")
        s_test = Settings(_env_file=None)
        assert s_test.API_EXPOSE_DOCS is False

    def test_docs_retornan_404_cuando_api_expose_docs_es_falso(self, monkeypatch):
        monkeypatch.setenv("API_EXPOSE_DOCS", "false")
        get_settings.cache_clear()
        app = create_app()
        client = TestClient(app)

        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        get_settings.cache_clear()


class TestMultiTenantProduccionRouter:
    @pytest.fixture
    def client_produccion(self):
        repo_proceso = InMemoryVariablesProcesoRepository()
        app = create_app()
        mock_repo_usuarios = MagicMock()
        mock_repo_usuarios.obtener_por_id.return_value = None
        app.dependency_overrides[get_usuarios_repository] = lambda: mock_repo_usuarios
        app.dependency_overrides[get_variables_proceso_repository] = lambda: repo_proceso
        app.dependency_overrides[get_registrar_lectura_use_case] = lambda: RegistrarLecturaProcesoUseCase(repo_proceso)
        app.dependency_overrides[verificar_maquina_de_lectura] = lambda: None
        return TestClient(app)

    def test_rol_sin_escritura_es_rechazado_con_403(self, client_produccion):
        token_invitado = _crear_token(rol="invitado")
        resp = client_produccion.post(
            "/api/v1/produccion/lecturas",
            json={
                "maquinaId": "prensa-01",
                "momento": datetime.now(timezone.utc).isoformat(),
                "variableTipo": "CONTEO_CORTES",
                "deltaValor": 1.0,
                "valorAcumulado": 100.0,
            },
            headers={"Authorization": f"Bearer {token_invitado}"},
        )
        assert resp.status_code == 403

    def test_maquina_no_configurada_es_rechazada_con_404(self, client_produccion):
        token_operador = _crear_token(rol="operador")
        resp = client_produccion.post(
            "/api/v1/produccion/lecturas",
            json={
                "maquinaId": "maquina-inexistente",
                "momento": datetime.now(timezone.utc).isoformat(),
                "variableTipo": "CONTEO_CORTES",
                "deltaValor": 1.0,
                "valorAcumulado": 100.0,
            },
            headers={"Authorization": f"Bearer {token_operador}"},
        )
        assert resp.status_code == 404
        assert resp.json()["detail"] == "maquina_no_encontrada"


class TestMitigacionDoSAnalitica:
    @pytest.fixture
    def client_analitica(self):
        app = create_app()
        mock_repo_usuarios = MagicMock()
        mock_repo_usuarios.obtener_por_id.return_value = None
        app.dependency_overrides[get_usuarios_repository] = lambda: mock_repo_usuarios
        app.dependency_overrides[resolver_planta_permitida] = lambda: "p1"

        mock_use_case_banco = MagicMock(spec=ConsultarAnaliticaPlantaUseCase)
        mock_use_case_consumo = MagicMock(spec=ReportarConsumoPeriodoUseCase)
        app.dependency_overrides[get_consultar_analitica_planta_use_case] = lambda: mock_use_case_banco
        app.dependency_overrides[get_reportar_consumo_periodo_use_case] = lambda: mock_use_case_consumo
        return TestClient(app)

    def test_banco_capacitores_valida_rango_dias_ge_7_le_60(self, client_analitica):
        token = _crear_token(rol="superadmin")

        # periodo_dias < 7 -> 422
        resp_menor = client_analitica.get(
            "/api/v1/analitica/banco-capacitores/planta?planta_id=p1&periodo_dias=5",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp_menor.status_code == 422

        # periodo_dias > 60 -> 422
        resp_mayor = client_analitica.get(
            "/api/v1/analitica/banco-capacitores/planta?planta_id=p1&periodo_dias=90",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp_mayor.status_code == 422

    def test_consumo_periodo_rechaza_rango_excesivo_o_invertido(self, client_analitica):
        token = _crear_token(rol="superadmin")

        t0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
        t_futuro = datetime(2026, 1, 1, tzinfo=timezone.utc)  # > 365 días

        t0_str = t0.strftime("%Y-%m-%dT%H:%M:%SZ")
        t_futuro_str = t_futuro.strftime("%Y-%m-%dT%H:%M:%SZ")

        resp_exceso = client_analitica.get(
            f"/api/v1/analitica/consumo-periodo/p1?desde={t0_str}&hasta={t_futuro_str}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp_exceso.status_code == 400
        assert "365" in resp_exceso.json()["detail"]

        resp_invertido = client_analitica.get(
            f"/api/v1/analitica/consumo-periodo/p1?desde={t_futuro_str}&hasta={t0_str}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp_invertido.status_code == 400


class TestWebSocketsOriginCSWSH:
    def test_websocket_rechaza_origin_no_autorizado(self):
        app = create_app()
        mock_repo_usuarios = MagicMock()
        mock_repo_usuarios.obtener_por_id.return_value = None
        app.dependency_overrides[get_usuarios_repository] = lambda: mock_repo_usuarios
        client = TestClient(app)
        token = _crear_token(rol="superadmin")

        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(
                "/ws/live",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Origin": "https://malicious-site.com",
                },
            ) as ws:
                ws.receive_json()
        assert exc_info.value.code == 1008
