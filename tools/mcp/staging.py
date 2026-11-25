"""tools/mcp/staging.py — Herramientas preliminares en staging para FastMCP.

Módulo de desacople (Issue #196, decisión 2026-11-11):
Todas las herramientas preliminares originales (Tools #1 a #10) han sido certificadas bajo
el estándar de 5 pilares y promovidas al servidor oficial en `tools/mcp/server.py`.
Este módulo preserva retrocompatibilidad reexportando las herramientas analíticas de facturación.
"""

from tools.mcp.server import (
    datamaq_auditar_balance_factura,
    datamaq_consultar_facturas_distribuidora,
)

__all__ = [
    "datamaq_auditar_balance_factura",
    "datamaq_consultar_facturas_distribuidora",
]
