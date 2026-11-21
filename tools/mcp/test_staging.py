"""tools/mcp/test_staging.py — Pruebas unitarias para las herramientas en staging de FastMCP."""

import httpx
import pytest

from tools.mcp.server import set_client
from tools.mcp.staging import (
    datamaq_auditar_balance_factura,
    datamaq_consultar_facturas_distribuidora,
    datamaq_diagnosticar_anomalias_electricas,
)


@pytest.fixture(autouse=True)
def limpiar_cliente():
    """Restaura el estado del cliente HTTP tras cada prueba."""
    yield
    set_client(None)


@pytest.mark.asyncio
async def test_datamaq_consultar_facturas_distribuidora_sin_y_con_anio():
    """Prueba la consulta del histórico de facturas y el filtrado opcional por año."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/sge/plantas/durax/facturas-distribuidora"
        return httpx.Response(
            200,
            json=[
                {
                    "id": "f-1",
                    "periodo": "2026-09",
                    "proveedor": "edesur",
                    "tarifa": "T3 BT",
                    "importe_total_ars": 5000000.00,
                    "importe_potencia_ars": 1200000.00,
                    "importe_energia_ars": 3000000.00,
                    "recargo_exceso_ars": 50000.00,
                    "penalizacion_reactiva_ars": 0.00,
                    "importe_impuestos_ars": 750000.00,
                    "potencia_contratada_punta_kw": 848.40,
                    "potencia_adquirida_punta_kw": 800.00,
                },
                {
                    "id": "f-2",
                    "periodo": "2025-12",
                    "proveedor": "edesur",
                    "tarifa": "T3 BT",
                    "importe_total_ars": 4500000.00,
                    "importe_potencia_ars": 1100000.00,
                    "importe_energia_ars": 2800000.00,
                    "recargo_exceso_ars": 0.00,
                    "penalizacion_reactiva_ars": 10000.00,
                    "importe_impuestos_ars": 590000.00,
                    "potencia_contratada_punta_kw": 848.40,
                    "potencia_adquirida_punta_kw": 790.00,
                },
            ],
        )

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    todas = await datamaq_consultar_facturas_distribuidora("durax")
    assert len(todas) == 2
    assert todas[0]["periodo"] == "2026-09"
    assert todas[0]["total_facturado_ars"] == 5000000.00

    solo_2026 = await datamaq_consultar_facturas_distribuidora("durax", anio=2026)
    assert len(solo_2026) == 1
    assert solo_2026[0]["periodo"] == "2026-09"

    solo_2024 = await datamaq_consultar_facturas_distribuidora("durax", anio=2024)
    assert len(solo_2024) == 0


def test_datamaq_auditar_balance_factura_cuadratura():
    """Prueba la validación determinista de balance contable con tolerancia de $1.00 ARS."""
    res_exacto = datamaq_auditar_balance_factura(
        total_facturado_ars=1000.00,
        cargo_potencia_ars=300.00,
        cargo_energia_ars=500.00,
        recargo_exceso_ars=50.00,
        penalizacion_reactiva_ars=50.00,
        otros_impuestos_ars=100.00,
    )
    assert res_exacto["cuadra"] is True
    assert res_exacto["discrepancia_ars"] == 0.0

    res_tolerancia = datamaq_auditar_balance_factura(
        total_facturado_ars=1000.50,
        cargo_potencia_ars=300.00,
        cargo_energia_ars=500.00,
        recargo_exceso_ars=50.00,
        penalizacion_reactiva_ars=50.00,
        otros_impuestos_ars=100.00,
    )
    assert res_tolerancia["cuadra"] is True
    assert abs(res_tolerancia["discrepancia_ars"] - 0.50) < 1e-4

    res_desbalance = datamaq_auditar_balance_factura(
        total_facturado_ars=1200.00,
        cargo_potencia_ars=300.00,
        cargo_energia_ars=500.00,
        recargo_exceso_ars=50.00,
        penalizacion_reactiva_ars=50.00,
        otros_impuestos_ars=100.00,
    )
    assert res_desbalance["cuadra"] is False
    assert abs(res_desbalance["discrepancia_ars"] - 200.00) < 1e-4
    assert "excede la tolerancia" in res_desbalance["mensaje"]


@pytest.mark.asyncio
async def test_datamaq_diagnosticar_anomalias_electricas():
    """Prueba el diagnóstico de desbalance de fases y anomalías de tensión/corriente."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "/telemetria/instantaneous/" in request.url.path:
            return httpx.Response(
                200,
                json=[
                    {
                        "voltage_a": 220.0,
                        "voltage_b": 221.0,
                        "voltage_c": 219.0,
                        "current_a": 100.0,
                        "current_b": 98.0,
                        "current_c": 102.0,
                        "desbalance_tension": 2.5,
                    },
                    {
                        "voltage_a": 250.0,
                        "voltage_b": 210.0,
                        "voltage_c": 180.0,
                        "current_a": 120.0,
                        "current_b": 50.0,
                        "current_c": 40.0,
                        "desbalance_tension": 18.0,
                    },
                ],
            )
        if "/telemetria/alerts/" in request.url.path:
            return httpx.Response(
                200,
                json=[
                    {
                        "tipo_alerta": "DESBALANCE_TENSION",
                        "severidad": "CRITICAL",
                        "mensaje": "Desbalance de tensión excede 15%",
                        "fecha_inicio": "2026-11-09T10:00:00Z",
                    }
                ],
            )
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    diag = await datamaq_diagnosticar_anomalias_electricas("medidor-1", horas=24)

    assert diag["dispositivo_id"] == "medidor-1"
    assert diag["muestras_analizadas"] == 2
    assert diag["supera_umbral_critico_15_pct"] is True
    assert diag["anomalias_sobretension_count"] == 1
    assert diag["anomalias_subtension_count"] == 1
    assert diag["alertas_abiertas_count"] == 1
    assert "degradada" in diag["diagnostico"].lower()
