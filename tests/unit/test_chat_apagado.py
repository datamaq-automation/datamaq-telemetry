"""tests/unit/test_chat_apagado.py — El chat anterior (`/copilot/chat`) no está expuesto (D1)."""

from fastapi.testclient import TestClient

from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.server import create_app


def test_copilot_chat_responde_404():
    app = create_app()
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u1", "rol": "superadmin"}
    response = TestClient(app).post("/api/v1/copilot/chat", json={"mensaje": "hola"})
    assert response.status_code == 404
