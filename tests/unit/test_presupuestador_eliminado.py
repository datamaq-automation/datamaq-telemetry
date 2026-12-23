"""tests/unit/test_presupuestador_eliminado.py — Los precios de venta no viven en telemetry (#295)."""

from fastapi.testclient import TestClient

from src.infrastructure.fastapi.server import create_app


def test_la_ruta_del_presupuestador_no_existe():
    resp = TestClient(create_app()).post("/api/v1/presupuestos/obra", json={})
    assert resp.status_code == 404
