"""tests/unit/test_limite_payload.py — Pruebas unitarias para LimitePayloadMiddleware (Control A.8.26)."""

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from src.infrastructure.fastapi.limite_payload import LimitePayloadMiddleware
from src.infrastructure.settings.config import Settings


def _crear_app_test(max_general: int = 1000, max_facturas: int = 5000) -> FastAPI:
    settings = Settings(
        _env_file=None,
        DEBUG=True,
        MAX_PAYLOAD_BYTES_GENERAL=max_general,
        MAX_PAYLOAD_BYTES_FACTURAS=max_facturas,
    )
    app = FastAPI()
    app.add_middleware(LimitePayloadMiddleware, settings=settings)

    @app.get("/ping")
    def ping():
        return {"ok": True}

    @app.post("/api/v1/telemetria/datos")
    async def recibir_datos(request: Request):
        cuerpo = await request.body()
        return {"recibido_bytes": len(cuerpo)}

    @app.post("/api/v1/analitica/facturas/upload")
    async def upload_factura(request: Request):
        cuerpo = await request.body()
        return {"factura_bytes": len(cuerpo)}

    return app


def test_get_request_no_es_afectado() -> None:
    app = _crear_app_test()
    client = TestClient(app)
    resp = client.get("/ping")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_post_dentro_del_limite_general_permitido() -> None:
    app = _crear_app_test(max_general=1000)
    client = TestClient(app)
    cuerpo = b"x" * 500
    resp = client.post(
        "/api/v1/telemetria/datos",
        content=cuerpo,
        headers={"Content-Length": str(len(cuerpo))},
    )
    assert resp.status_code == 200
    assert resp.json() == {"recibido_bytes": 500}


def test_post_excediendo_limite_general_retorna_413() -> None:
    app = _crear_app_test(max_general=1000)
    client = TestClient(app)
    cuerpo = b"x" * 1500
    resp = client.post(
        "/api/v1/telemetria/datos",
        content=cuerpo,
        headers={"Content-Length": str(len(cuerpo))},
    )
    assert resp.status_code == 413
    assert "Payload Too Large" in resp.json()["detail"]


def test_ruta_facturas_admite_payload_ampliado() -> None:
    app = _crear_app_test(max_general=1000, max_facturas=5000)
    client = TestClient(app)

    # 2500 bytes excede el general (1000) pero está dentro de facturas (5000)
    cuerpo = b"f" * 2500
    resp = client.post(
        "/api/v1/analitica/facturas/upload",
        content=cuerpo,
        headers={"Content-Length": str(len(cuerpo))},
    )
    assert resp.status_code == 200
    assert resp.json() == {"factura_bytes": 2500}

    # Si excede también el límite de facturas (>5000) -> 413
    cuerpo_grande = b"f" * 6000
    resp_grande = client.post(
        "/api/v1/analitica/facturas/upload",
        content=cuerpo_grande,
        headers={"Content-Length": str(len(cuerpo_grande))},
    )
    assert resp_grande.status_code == 413
    assert "Payload Too Large" in resp_grande.json()["detail"]


def test_payload_streaming_chunked_excedido_retorna_413() -> None:
    app = _crear_app_test(max_general=1000)
    client = TestClient(app)

    def stream_generator():
        # Envía chunks sin Content-Length precalculado
        for _ in range(5):
            yield b"c" * 300  # Total = 1500 bytes > 1000

    resp = client.post("/api/v1/telemetria/datos", content=stream_generator())
    assert resp.status_code == 413
    assert "Payload Too Large" in resp.json()["detail"]
