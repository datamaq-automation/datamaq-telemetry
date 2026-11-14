"""tests/unit/test_resumen_logs_vps.py — Tests unitarios de scripts/resumen_logs_vps.py (sin VPS)."""

import json
from unittest.mock import patch

from scripts.resumen_logs_vps import (
    calcular_metricas_disco,
    evaluar_alerta_disco,
    normalizar_uri,
    resumir,
)


def _entrada_json(evento, nivel, **campos):
    payload = {"event": evento, "level": nivel, **campos}
    return {"MESSAGE": json.dumps(payload)}


def _entrada_texto(msg):
    return {"MESSAGE": msg}


def test_telemetria_desglosa_alerta_por_tipo_mqtt_por_topico_y_404_por_path():
    entradas = [
        _entrada_json("alerta_calidad_energia_detectada", "warning", tipo="SOBRETENSION"),
        _entrada_json("alerta_calidad_energia_detectada", "warning", tipo="SOBRETENSION"),
        _entrada_json("alerta_calidad_energia_detectada", "warning", tipo="BAJO_FACTOR_POTENCIA"),
        _entrada_json("mqtt_mensaje_duplicado", "warning", topico="m/wifi/AAA/acc"),
        _entrada_json("ruta_no_encontrada", "warning", path="/api/graphql", ip="10.0.0.1"),
    ]
    salida = resumir(entradas, "datamaq-telemetry", es_json=True)
    assert "alerta_calidad_energia_detectada: 3" in salida
    assert "tipo=SOBRETENSION: 2" in salida
    assert "tipo=BAJO_FACTOR_POTENCIA: 1" in salida
    assert "topico=m/wifi/AAA/acc: 1" in salida
    assert "path=/api/graphql: 1" in salida
    # la IP del cliente no se imprime
    assert "10.0.0.1" not in salida


def test_errores_json_cuentan_como_errores():
    entradas = [_entrada_json("fallo_x", "error"), _entrada_json("fallo_y", "critical")]
    salida = resumir(entradas, "datamaq-telemetry", es_json=True)
    assert "errores: 2" in salida


def test_isftn_separa_csp_de_otros_warnings_y_agrupa_cloudflare():
    csp = {
        "csp-report": {
            "blocked-uri": "https://static.cloudflareinsights.com/beacon.min.js/vce70abc",
            "violated-directive": "script-src-elem",
        }
    }
    entradas = [
        _entrada_texto("2026-10-27T10:00:00 WARNING app: Violación CSP reportada: " + json.dumps(csp)),
        _entrada_texto("2026-10-27T10:00:01 WARNING app: Violación CSP reportada: " + json.dumps(csp)),
        _entrada_texto("2026-10-27T10:00:02 WARNING app: cache miss 17"),
        _entrada_texto("2026-10-27T10:00:03 ERROR app: boom"),
    ]
    salida = resumir(entradas, "isftn199", es_json=False)
    assert "warnings CSP (Content-Security-Policy): 2" in salida
    assert "blocked-uri https://static.cloudflareinsights.com/beacon.min.js: 2" in salida
    assert "otros warnings de texto: 1" in salida
    assert "errores: 1" in salida


def test_csp_con_json_roto_no_rompe_el_resumen():
    entradas = [_entrada_texto("WARNING app: Violación CSP reportada: {no-json}")]
    salida = resumir(entradas, "isftn199", es_json=False)
    assert "sin detalle parseable: 1" in salida


def test_modo_plano_sin_sangrias_ni_marco():
    entradas = [_entrada_json("ruta_no_encontrada", "warning", path="/x")]
    salida = resumir(entradas, "datamaq-telemetry", es_json=True, plano=True)
    lineas = salida.splitlines()
    assert lineas[0] == "datamaq-telemetry (últimas 24 h)"
    assert all(not linea.startswith(" ") or linea.startswith("  - ") for linea in lineas)
    assert "==" not in salida
    assert "- path=/x: 1" in salida


def test_normalizar_uri_quita_version_de_recurso_js():
    assert normalizar_uri("https://x.test/beacon.min.js/vce701abc") == "https://x.test/beacon.min.js"
    assert normalizar_uri("wasm-eval") == "wasm-eval"


def test_evaluar_alerta_disco_casos_borde():
    # Menor al 80% y espacio amplio: OK
    ok = evaluar_alerta_disco(79.9, 10.0)
    assert ok["alerta"] is False
    assert ok["nivel"] == "OK"

    # Umbral preventivo exacto al 80.0%
    prev_80 = evaluar_alerta_disco(80.0, 6.0)
    assert prev_80["alerta"] is True
    assert prev_80["nivel"] == "PREVENTIVA"

    # Caso real VPS: 80.3% usado (5.3 GB libres)
    prev_real = evaluar_alerta_disco(80.3, 5.3)
    assert prev_real["alerta"] is True
    assert prev_real["nivel"] == "PREVENTIVA"

    # 84.9%: Preventiva
    prev_84 = evaluar_alerta_disco(84.9, 5.1)
    assert prev_84["alerta"] is True
    assert prev_84["nivel"] == "PREVENTIVA"

    # Umbral crítico exacto al 85.0%
    crit_85 = evaluar_alerta_disco(85.0, 5.0)
    assert crit_85["alerta"] is True
    assert crit_85["nivel"] == "CRITICA"

    # Espacio libre inferior a 3 GB fuerza estado crítico aunque uso_pct sea menor
    crit_libre = evaluar_alerta_disco(75.0, 2.5)
    assert crit_libre["alerta"] is True
    assert crit_libre["nivel"] == "CRITICA"


@patch("shutil.disk_usage")
def test_calcular_metricas_disco_calcula_gib_y_alerta(mock_disk_usage):
    # Simular 100 GB total, 80.3 GB usado, 19.7 GB libre
    gb = 1024**3
    mock_disk_usage.return_value = (100 * gb, 80.3 * gb, 19.7 * gb)

    metricas = calcular_metricas_disco("/var")
    assert metricas["total_gb"] == 100.0
    assert metricas["usado_gb"] == 80.3
    assert metricas["libre_gb"] == 19.7
    assert metricas["uso_pct"] == 80.3
    assert metricas["alerta"] is True
    assert metricas["nivel"] == "PREVENTIVA"


def test_resumir_con_disco_incluye_linea_servidor():
    entradas = [_entrada_json("ruta_no_encontrada", "warning", path="/x")]
    disco_data = {
        "uso_pct": 80.3,
        "libre_gb": 5.3,
        "alerta": True,
        "nivel": "PREVENTIVA",
    }
    salida = resumir(entradas, "datamaq-telemetry", es_json=True, plano=True, disco=disco_data)
    assert "disco: 80.3% usado (5.3 GB libres) [PREVENTIVA]" in salida


def test_isftn_muestras_reales_limpian_prefijo_warning_sin_duplicar_grupos():
    """Valida muestras reales de isftn199 eliminando prefijos WARNING/WARNING (texto)."""
    entradas = [
        _entrada_texto("WARNING (texto): sesion expirada para usuario 42"),
        _entrada_texto("WARNING (texto): sesion expirada para usuario 88"),
        _entrada_texto("2026-11-14T03:15:00 WARNING app: sesion expirada para usuario 105"),
        _entrada_texto("WARNING:root:conexion lenta a backend"),
        _entrada_texto("[WARNING] tasa de peticiones elevada en /api/v1/login"),
    ]
    salida = resumir(entradas, "isftn199", es_json=False, plano=True)

    # Las 3 sesiones expiradas con distintos IDs y prefijos deben agruparse limpiamente
    assert "- sesion expirada para usuario N: 3" in salida
    assert "- conexion lenta a backend: 1" in salida
    assert "- tasa de peticiones elevada en /api/vN/login: 1" in salida
    # No debe existir ningun grupo con "WARNING (texto)" ni "WARNING app"
    assert "WARNING (texto): 1" not in salida
    assert "WARNING app" not in salida
