"""tests/unit/test_mcp_staging.py — Pruebas unitarias para las herramientas en staging de FastMCP."""

from tools.mcp.staging import (
    datamaq_auditar_balance_factura,
)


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
