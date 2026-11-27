"""tests/unit/test_mcp_server.py — Pruebas unitarias para el Servidor MCP DataMaq."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from mcp.server.fastmcp import Context

from tools.mcp.server import (
    _advertencias_calidad,
    _cobertura_fases,
    _limpiar_rate_limit_pat,
    datamaq_analizar_factor_potencia,
    datamaq_auditar_balance_factura,
    datamaq_consultar_alertas,
    datamaq_consultar_calidad_enre628,
    datamaq_consultar_facturas_distribuidora,
    datamaq_consultar_penalizaciones,
    datamaq_consultar_potencia_reciente,
    datamaq_diagnosticar_anomalias_electricas,
    datamaq_listar_plantas,
    datamaq_optimizar_capacidad_convenida,
    datamaq_reportar_consumo_periodo,
    mcp,
    set_client,
)


@pytest.fixture(autouse=True)
def limpiar_cliente():
    """Restaura el estado del cliente HTTP tras cada prueba."""
    yield
    set_client(None)


def test_herramientas_registradas():
    """Valida que exactamente las herramientas certificadas estén registradas."""
    tools = mcp._tool_manager.list_tools()
    nombres_herramientas = {t.name for t in tools}

    esperadas = {
        "datamaq_listar_plantas",
        "datamaq_optimizar_capacidad_convenida",
        "datamaq_analizar_factor_potencia",
        "datamaq_reportar_consumo_periodo",
        "datamaq_consultar_calidad_enre628",
        "datamaq_consultar_alertas",
        "datamaq_consultar_penalizaciones",
        "datamaq_consultar_potencia_reciente",
        "datamaq_diagnosticar_anomalias_electricas",
        "datamaq_consultar_facturas_distribuidora",
        "datamaq_auditar_balance_factura",
    }
    assert nombres_herramientas == esperadas, f"Diferencia en herramientas: {nombres_herramientas ^ esperadas}"


@pytest.mark.asyncio
async def test_datamaq_listar_plantas():
    """Prueba datamaq_listar_plantas con MockTransport y validación de token Bearer."""
    solicitudes_recibidas: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        solicitudes_recibidas.append(request)
        assert request.url.path == "/api/v1/plantas"
        assert request.headers.get("Authorization") == "Bearer token-secreto-123"
        return httpx.Response(
            200,
            json=[
                {"id": "planta-alpha", "nombre": "Planta Alpha", "organizacion_id": "org-1"},
                {"id": "planta-beta", "nombre": "Planta Beta", "organizacion_id": "org-1"},
            ],
        )

    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://datamaq.local",
        headers={"Authorization": "Bearer token-secreto-123"},
    )
    set_client(mock_client)

    plantas = await datamaq_listar_plantas()

    assert len(plantas) == 2
    assert plantas[0]["id"] == "planta-alpha"
    assert plantas[1]["nombre"] == "Planta Beta"
    assert len(solicitudes_recibidas) == 1


@pytest.mark.asyncio
async def test_manejo_errores_401_no_autorizado():
    """Verifica que un error 401 proporcione un mensaje claro sobre autenticación."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "Token expirado o ausente"})

    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://datamaq.local",
    )
    set_client(mock_client)

    with pytest.raises(RuntimeError) as exc_info:
        await datamaq_listar_plantas()

    assert "401" in str(exc_info.value)
    assert "DATAMAQ_AUTH_TOKEN" in str(exc_info.value)


@pytest.mark.asyncio
async def test_manejo_errores_404_no_encontrado():
    """Verifica que un error 404 identifique claramente la ausencia del recurso."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Planta inexistente"})

    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://datamaq.local",
    )
    set_client(mock_client)

    with pytest.raises(RuntimeError) as exc_info:
        await datamaq_optimizar_capacidad_convenida(planta_id="planta-fantasma")

    assert "404" in str(exc_info.value)
    assert "Planta inexistente" in str(exc_info.value)


@pytest.mark.asyncio
async def test_propagacion_token_desde_context_header():
    """Verifica que el token Bearer recibido en el contexto FastMCP viaje a la API."""
    token_esperado = "jwt-dinamico-oauth-12345"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == f"Bearer {token_esperado}"
        return httpx.Response(200, json=[{"id": "p1", "nombre": "P1", "organizacion_id": "o1"}])

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    mock_request = MagicMock()
    mock_request.headers = {"authorization": f"Bearer {token_esperado}"}
    mock_context = MagicMock(spec=Context)
    mock_context.request_context.request = mock_request

    resultado = await datamaq_listar_plantas(ctx=mock_context)
    assert len(resultado) == 1
    assert resultado[0]["id"] == "p1"


@pytest.mark.asyncio
async def test_propagacion_token_desde_variable_entorno(monkeypatch: pytest.MonkeyPatch):
    """Verifica el fallback a DATAMAQ_AUTH_TOKEN cuando se ejecuta en CLI stdio."""
    token_env = "jwt-stdio-67890"
    monkeypatch.setenv("DATAMAQ_AUTH_TOKEN", token_env)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == f"Bearer {token_env}"
        return httpx.Response(200, json=[{"id": "p2", "nombre": "P2", "organizacion_id": "o1"}])

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    resultado = await datamaq_listar_plantas(ctx=None)
    assert len(resultado) == 1
    assert resultado[0]["id"] == "p2"


@pytest.mark.asyncio
async def test_prioridad_header_sobre_variable_entorno(monkeypatch: pytest.MonkeyPatch):
    """Valida que el token del Header (OAuth) tenga precedencia sobre la variable de entorno."""
    monkeypatch.setenv("DATAMAQ_AUTH_TOKEN", "token-env-ignorado")
    token_header = "token-header-prioritario"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == f"Bearer {token_header}"
        return httpx.Response(200, json=[{"id": "p3", "nombre": "P3", "organizacion_id": "o1"}])

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    mock_request = MagicMock()
    mock_request.headers = {"authorization": f"Bearer {token_header}"}
    mock_context = MagicMock(spec=Context)
    mock_context.request_context.request = mock_request

    resultado = await datamaq_listar_plantas(ctx=mock_context)
    assert len(resultado) == 1
    assert resultado[0]["id"] == "p3"


@pytest.mark.asyncio
async def test_error_sin_token_cuando_no_hay_cliente_mock(monkeypatch: pytest.MonkeyPatch):
    """Verifica que sin _custom_client ni DATAMAQ_AUTH_TOKEN ni Header se emita RuntimeError 401."""
    monkeypatch.delenv("DATAMAQ_AUTH_TOKEN", raising=False)
    set_client(None)

    with pytest.raises(RuntimeError) as exc_info:
        await datamaq_listar_plantas(ctx=None)

    assert "401" in str(exc_info.value)
    assert "No se suministró token de autenticación" in str(exc_info.value)


def test_archivo_claude_desktop_config_valido():
    """Valida la integridad del archivo de configuración claude_desktop_config.json."""
    config_path = Path(__file__).resolve().parents[2] / "tools" / "mcp" / "claude_desktop_config.json"
    assert config_path.exists(), "El archivo claude_desktop_config.json no existe"

    with open(config_path, encoding="utf-8") as f:
        config = json.load(f)

    assert "mcpServers" in config
    assert "datamaq" in config["mcpServers"]
    datamaq_cfg = config["mcpServers"]["datamaq"]
    assert datamaq_cfg["command"] == "python"
    assert datamaq_cfg["args"] == ["-m", "tools.mcp.server"]
    assert "env" in datamaq_cfg
    assert "DATAMAQ_API_URL" in datamaq_cfg["env"]
    assert "DATAMAQ_AUTH_TOKEN" in datamaq_cfg["env"]


def test_servidor_arranque_stdio():
    """Verifica que tools.mcp.server arranque e interactúe por stdio con initialize JSON-RPC."""
    env = os.environ.copy()
    env["DATAMAQ_AUTH_TOKEN"] = "token-dummy-arranque"

    proc = subprocess.Popen(
        [sys.executable, "-m", "tools.mcp.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )

    peticion_init: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test-client", "version": "1.0.0"},
        },
    }

    try:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(peticion_init) + "\n")
        proc.stdin.flush()

        assert proc.stdout is not None
        linea = proc.stdout.readline()
        assert linea, "El servidor no respondió por stdout"

        respuesta = json.loads(linea)
        assert respuesta.get("id") == 1
        assert "result" in respuesta
        assert respuesta["result"]["serverInfo"]["name"] == "datamaq-mcp"
        assert "tools" in respuesta["result"]["capabilities"]
    finally:
        proc.terminate()
        proc.wait(timeout=3)


def _handler_con_ubicacion(request: httpx.Request) -> httpx.Response:
    """Responde como la API real: la planta trae dirección y coordenadas, también anidadas en otras respuestas."""
    planta = {
        "id": "planta-alpha",
        "organizacion_id": "org-1",
        "nombre": "Planta Alpha",
        "slug": "planta-alpha",
        "direccion": "Av. Siempre Viva 742",
        "latitud": -34.6,
        "longitud": -58.4,
        "creado_en": "2026-01-01T00:00:00Z",
        "actualizado_en": "2026-01-01T00:00:00Z",
    }
    ruta = request.url.path
    if ruta == "/api/v1/plantas":
        return httpx.Response(200, json=[planta])
    if ruta == "/api/v1/dispositivos":
        return httpx.Response(
            200,
            json=[
                {
                    "id": "medidor-alpha",
                    "nombre": "Medidor Principal",
                    "ubicacion_tag": "TGBT General",
                    "direccion": "Av. Siempre Viva 742",
                    "latitud": -34.6,
                    "longitud": -58.4,
                }
            ],
        )
    if ruta == "/api/v1/alertas":
        return httpx.Response(
            200,
            json=[
                {
                    "id": 101,
                    "dispositivo_id": "medidor-alpha",
                    "tipo_alerta": "TI_INVERTIDO",
                    "severidad": "CRITICAL",
                    "mensaje": "Fase en contrafase",
                    "direccion": "Av. Siempre Viva 742",
                    "latitud": -34.6,
                    "longitud": -58.4,
                }
            ],
        )
    if ruta == "/api/v1/analitica/penalizaciones/planta":
        return httpx.Response(
            200,
            json={
                "planta_id": "planta-alpha",
                "penalizacion_estimada_ars": 15000.0,
                "direccion": "Av. Siempre Viva 742",
                "latitud": -34.6,
                "longitud": -58.4,
            },
        )
    if ruta.startswith("/api/v1/telemetria/instantaneous/"):
        return httpx.Response(
            200,
            json=[
                {
                    "registrado_en": "2026-10-10T12:00:00Z",
                    "net_active_power_W": 30000.0,
                    "net_reactive_power_VAR": 10000.0,
                    "direccion": "Av. Siempre Viva 742",
                    "latitud": -34.6,
                    "longitud": -58.4,
                    "fase_r": {"net_active_power_W": 10000.0},
                }
            ],
        )
    return httpx.Response(200, json={"planta": planta, "direccion": "Av. Siempre Viva 742", "valor": 1.0})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "herramienta,argumentos",
    [
        (datamaq_listar_plantas, {}),
        (datamaq_optimizar_capacidad_convenida, {"planta_id": "planta-alpha"}),
        (datamaq_reportar_consumo_periodo, {"planta_id": "planta-alpha"}),
        (datamaq_consultar_calidad_enre628, {"planta_id": "planta-alpha"}),
        (datamaq_consultar_alertas, {"planta_id": "planta-alpha"}),
        (datamaq_consultar_penalizaciones, {"planta_id": "planta-alpha"}),
        (datamaq_consultar_potencia_reciente, {"planta_id": "planta-alpha"}),
    ],
)
async def test_ninguna_herramienta_expone_direccion_ni_coordenadas(herramienta, argumentos):
    """Contrato de #37: ninguna herramienta del MCP devuelve direccion, latitud ni longitud, a ninguna profundidad."""
    set_client(
        httpx.AsyncClient(transport=httpx.MockTransport(_handler_con_ubicacion), base_url="http://datamaq.local")
    )

    resultado = await herramienta(**argumentos)

    serializado = json.dumps(resultado)
    for clave in ("direccion", "latitud", "longitud"):
        assert f'"{clave}"' not in serializado, f"La clave {clave} fue expuesta por {herramienta.__name__}"


@pytest.mark.asyncio
async def test_listar_plantas_solo_devuelve_los_campos_de_identificacion():
    """Lista blanca estricta de datamaq_listar_plantas: solo id, organizacion_id, nombre, slug, creado_en, actualizado_en."""

    def handler(request: httpx.Request) -> httpx.Response:
        planta = {
            "id": "p1",
            "organizacion_id": "org1",
            "nombre": "Planta 1",
            "slug": "planta-1",
            "creado_en": "2026-01-01T00:00:00Z",
            "actualizado_en": "2026-01-02T00:00:00Z",
            "direccion": "Ruta 2 km 45",
            "latitud": -34.9,
            "longitud": -58.0,
            "campo_interno": "secreto",
        }
        return httpx.Response(200, json=[planta])

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    plantas = await datamaq_listar_plantas()
    assert len(plantas) == 1
    assert set(plantas[0].keys()) == {"id", "organizacion_id", "nombre", "slug", "creado_en", "actualizado_en"}


@pytest.mark.asyncio
async def test_datamaq_optimizar_capacidad_convenida():
    """Prueba la optimización de potencia CSC y el retorno del descargo legal."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/analitica/optimizacion-csc/durax"
        return httpx.Response(
            200,
            json={
                "planta_id": "durax",
                "distribuidora": "edesur",
                "esquema_potencia": "capacidad_unica",
                "capacidad_actual_kw": 848.40,
                "capacidad_sugerida_kw": 750.00,
                "ahorro_anual_estimado_ars": 1250000.50,
                "costo_anual_actual_ars": 15000000.00,
                "costo_anual_optimizado_ars": 13749999.50,
                "metodo": "cuantil_un_tercio",
                "disclaimer_legal": (
                    "Este informe constituye una estimación técnica no vinculante basada en la "
                    "Res. ENRE 303/2025. La modificación formal de la capacidad convenida requiere "
                    "gestión expresa ante la distribuidora concesionaria."
                ),
                "cant_facturas_analizadas": 12,
                "potencias_adquiridas_kw": [720.0, 740.0, 760.0],
                "desglose_mensual": [],
            },
        )

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    res = await datamaq_optimizar_capacidad_convenida("durax")

    assert res["planta_id"] == "durax"
    assert res["capacidad_sugerida_kw"] == 750.00
    assert res["ahorro_anual_estimado_ars"] == 1250000.50
    assert "Res. ENRE 303/2025" in res["disclaimer_legal"]


@pytest.mark.asyncio
async def test_aislamiento_multitenant_rechaza_planta_ajena():
    def handler(request: httpx.Request) -> httpx.Response:
        # La API de DataMaq valida planta_ownership y retorna 403 ante una planta ajena
        if "planta-ajena-no-autorizada" in request.url.path:
            return httpx.Response(
                403,
                json={"detail": "acceso_denegado_planta: la planta no pertenece a la organización del usuario"},
            )
        return httpx.Response(200, json={})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    with pytest.raises(RuntimeError) as exc_info:
        await datamaq_optimizar_capacidad_convenida(planta_id="planta-ajena-no-autorizada")

    assert "403" in str(exc_info.value)
    assert "Acceso denegado" in str(exc_info.value)


@pytest.mark.asyncio
async def test_rate_limit_defensivo_pat_60_req_min():
    _limpiar_rate_limit_pat()
    token_pat = "dmk_live_testrate1234567890abcdef"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == f"Bearer {token_pat}"
        return httpx.Response(200, json=[{"id": "planta-alpha"}])

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    # Creamos un Context simulado con el token Bearer PAT
    mock_request = MagicMock()
    mock_request.headers = {"authorization": f"Bearer {token_pat}"}
    mock_context = MagicMock()
    mock_context.request_context.request = mock_request

    # Ejecutar 60 peticiones exitosas
    for _ in range(60):
        plantas = await datamaq_listar_plantas(ctx=mock_context)
        assert len(plantas) == 1

    # La petición 61 debe ser rechazada por 429
    with pytest.raises(RuntimeError) as exc_info:
        await datamaq_listar_plantas(ctx=mock_context)

    assert "429" in str(exc_info.value)
    assert "Límite excedido" in str(exc_info.value)

    # Limpiar y verificar que vuelve a permitir peticiones
    _limpiar_rate_limit_pat()
    plantas_tras_limpieza = await datamaq_listar_plantas(ctx=mock_context)
    assert len(plantas_tras_limpieza) == 1


# ==============================================================================
# TOOL #2: datamaq_analizar_factor_potencia (Res. ENRE 628/2024)
# ==============================================================================


@pytest.mark.asyncio
async def test_datamaq_analizar_factor_potencia_alerta_requiere_compensacion():
    """Valida el cálculo de compensación para una planta en estado 'Alerta' (0.85 <= cos phi < 0.95)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/banco-capacitores/planta":
            assert request.url.params.get("planta_id") == "planta-pacheco"
            assert request.url.params.get("periodo_dias") == "30"
            return httpx.Response(
                200,
                json={
                    "planta_id": "planta-pacheco",
                    "periodo_dias": 30,
                    "potencia_activa_promedio_kw": 125.4,
                    "potencia_reactiva_promedio_kvar": 58.2,
                    "potencia_reactiva_max_kvar": 85.0,
                    "fp_promedio": 0.88,
                    "fp_objetivo": 0.96,
                    "qc_necesaria_kvar": 21.6,
                    "banco_comercial_sugerido_kvar": 25.0,
                    "escalones_sugeridos_kvar": [10.0, 15.0],
                    "sobrecompensacion_sostenida": False,
                    "razon_no_recomendacion": None,
                },
            )
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[{"id": "dev-1", "nombre": "Tablero Principal"}])
        if request.url.path.startswith("/api/v1/telemetria/instantaneous/"):
            return httpx.Response(
                200,
                json=[
                    {
                        "fase_r": {"net_active_power_W": 40000.0},
                        "fase_s": {"net_active_power_W": 40000.0},
                        "fase_t": {"net_active_power_W": 40000.0},
                    }
                ],
            )
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={"detail": "Not found"})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    resultado = await datamaq_analizar_factor_potencia(planta_id="planta-pacheco", periodo_dias=30)

    assert resultado["planta_id"] == "planta-pacheco"
    assert resultado["fp_promedio"] == 0.88
    assert resultado["estado_normativo"] == "Alerta"
    assert resultado["qc_necesaria_kvar"] == 21.6
    assert resultado["banco_comercial_sugerido_kvar"] == 25.0
    assert resultado["escalones_sugeridos_kvar"] == [10.0, 15.0]
    assert len(resultado["medidores"]) == 1
    assert resultado["advertencias_calidad"] == []


@pytest.mark.asyncio
async def test_datamaq_analizar_factor_potencia_critico_penalizado():
    """Valida clasificación 'Crítico/Penalizado' cuando cos phi < 0.85."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/banco-capacitores/planta":
            return httpx.Response(
                200,
                json={
                    "planta_id": "planta-critica",
                    "periodo_dias": 30,
                    "potencia_activa_promedio_kw": 200.0,
                    "fp_promedio": 0.78,
                    "fp_objetivo": 0.96,
                    "qc_necesaria_kvar": 65.4,
                    "banco_comercial_sugerido_kvar": 75.0,
                    "escalones_sugeridos_kvar": [25.0, 50.0],
                    "sobrecompensacion_sostenida": False,
                },
            )
        if request.url.path in ("/api/v1/dispositivos", "/api/v1/alertas"):
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={"detail": "Not found"})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    resultado = await datamaq_analizar_factor_potencia(planta_id="planta-critica", periodo_dias=30)

    assert resultado["estado_normativo"] == "Crítico/Penalizado"
    assert resultado["qc_necesaria_kvar"] == 65.4


@pytest.mark.asyncio
async def test_datamaq_analizar_factor_potencia_conforme_qc_cero():
    """Valida que una planta conforme (cos phi >= 0.95) no requiera compensación (qc = 0.0)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/banco-capacitores/planta":
            return httpx.Response(
                200,
                json={
                    "planta_id": "planta-optima",
                    "periodo_dias": 30,
                    "potencia_activa_promedio_kw": 150.0,
                    "fp_promedio": 0.97,
                    "fp_objetivo": 0.96,
                    "qc_necesaria_kvar": None,
                    "banco_comercial_sugerido_kvar": None,
                    "escalones_sugeridos_kvar": [],
                    "sobrecompensacion_sostenida": False,
                    "razon_no_recomendacion": "FP superior o igual a 0.95",
                },
            )
        if request.url.path in ("/api/v1/dispositivos", "/api/v1/alertas"):
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={"detail": "Not found"})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    resultado = await datamaq_analizar_factor_potencia(planta_id="planta-optima", periodo_dias=30)

    assert resultado["estado_normativo"] == "Conforme"
    assert resultado["qc_necesaria_kvar"] == 0.0
    assert resultado["banco_comercial_sugerido_kvar"] == 0.0
    assert resultado["escalones_sugeridos_kvar"] == []
    assert resultado["confiabilidad_calculo"] == "CONFIABLE"
    assert resultado["advertencia_critica"] is None


@pytest.mark.asyncio
async def test_datamaq_analizar_factor_potencia_manejo_defensivo_error():
    """Valida el manejo estructurado de errores defensivo si la planta no existe o la API falla."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Planta inexistente"})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    resultado = await datamaq_analizar_factor_potencia(planta_id="planta-fantasma", periodo_dias=30)

    assert resultado.get("error") is True
    assert resultado.get("planta_id") == "planta-fantasma"
    assert "No se pudo obtener la analítica" in resultado.get("mensaje", "")


@pytest.mark.asyncio
async def test_datamaq_analizar_factor_potencia_advertencias_calidad_ti():
    """Valida que alertas abiertas de TI_INVERTIDO o POTENCIA_NEGATIVA se propaguen en advertencias_calidad."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/banco-capacitores/planta":
            return httpx.Response(
                200,
                json={
                    "planta_id": "planta-ti",
                    "periodo_dias": 30,
                    "potencia_activa_promedio_kw": 100.0,
                    "fp_promedio": 0.82,
                    "qc_necesaria_kvar": 30.0,
                },
            )
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[{"id": "med-ti", "ubicacion_tag": "Acometida TI"}])
        if request.url.path.startswith("/api/v1/telemetria/instantaneous/"):
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(
                200,
                json=[
                    {
                        "dispositivo_id": "med-ti",
                        "tipo_alerta": "TI_INVERTIDO",
                        "mensaje": "Transformador de corriente invertido en Fase S",
                    }
                ],
            )
        return httpx.Response(404, json={"detail": "Not found"})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    resultado = await datamaq_analizar_factor_potencia(planta_id="planta-ti", periodo_dias=30)

    assert len(resultado["advertencias_calidad"]) == 1
    assert resultado["advertencias_calidad"][0]["tipo_alerta"] == "TI_INVERTIDO"
    assert resultado["advertencias_calidad"][0]["dispositivo_tag"] == "Acometida TI"
    assert resultado["confiabilidad_calculo"] == "NO_CONFIABLE"
    assert "anomalía crítica de TI" in (resultado["advertencia_critica"] or "")


@pytest.mark.asyncio
async def test_datamaq_analizar_factor_potencia_recoleccion_concurrente_multiples_medidores():
    """Valida que la recolección de múltiples medidores se ejecute concurrentemente y tolere fallos individuales."""
    medidores_consultados: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/banco-capacitores/planta":
            return httpx.Response(
                200,
                json={
                    "planta_id": "planta-multi",
                    "periodo_dias": 30,
                    "potencia_activa_promedio_kw": 300.0,
                    "fp_promedio": 0.91,
                    "qc_necesaria_kvar": 40.0,
                },
            )
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(
                200,
                json=[
                    {"id": "dev-1", "nombre": "Tablero A"},
                    {"id": "dev-2", "nombre": "Tablero B"},
                    {"id": "dev-3", "nombre": "Tablero C"},
                ],
            )
        if request.url.path == "/api/v1/telemetria/instantaneous/dev-1":
            medidores_consultados.append("dev-1")
            return httpx.Response(200, json=[{"fase_r": {"net_active_power_W": 10000.0}}])
        if request.url.path == "/api/v1/telemetria/instantaneous/dev-2":
            medidores_consultados.append("dev-2")
            return httpx.Response(200, json=[{"fase_r": {"net_active_power_W": 20000.0}}])
        if request.url.path == "/api/v1/telemetria/instantaneous/dev-3":
            medidores_consultados.append("dev-3")
            # Simula fallo en uno de los medidores concurrentes (500)
            return httpx.Response(500, json={"detail": "Error en medidor 3"})
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={"detail": "Not found"})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    resultado = await datamaq_analizar_factor_potencia(planta_id="planta-multi", periodo_dias=30)

    assert set(medidores_consultados) == {"dev-1", "dev-2", "dev-3"}
    assert len(resultado["medidores"]) == 2
    assert resultado["dispositivos_con_error"] == ["dev-3"]


@pytest.mark.asyncio
async def test_datamaq_reportar_consumo_periodo_exito_con_franjas():
    """Valida reporte consolidado con discriminación por franja horaria."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/analitica/consumo-periodo/planta-beta"
        assert request.url.params.get("dias") == "15"
        return httpx.Response(
            200,
            json={
                "planta_id": "planta-beta",
                "periodo_desde": "2026-10-01T00:00:00Z",
                "periodo_hasta": "2026-10-15T23:59:59Z",
                "energia_activa_total_kwh": 50000.50,
                "energia_reactiva_total_kvarh": 15000.25,
                "energia_punta_kwh": 12000.0,
                "energia_resto_kwh": 26000.50,
                "energia_valle_kwh": 12000.0,
                "factor_potencia_medio": 0.96,
                "estado_franjas": "configuradas",
                "distribuidora": "edelap",
                "tarifa": "T5",
                "dispositivos_involucrados": ["dev-acometida-1"],
                "descargo_tecnico": "Cálculo conforme a cuadro tarifario EDELAP.",
            },
        )

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    res = await datamaq_reportar_consumo_periodo(planta_id="planta-beta", dias=15)

    assert res["planta_id"] == "planta-beta"
    assert res["estado_franjas"] == "configuradas"
    assert res["energia_activa_total_kwh"] == 50000.50
    assert res["energia_punta_kwh"] == 12000.0
    assert res["factor_potencia_medio"] == 0.96
    assert res["distribuidora"] == "edelap"


@pytest.mark.asyncio
async def test_datamaq_reportar_consumo_periodo_sin_franjas():
    """Valida reporte consolidado para planta con contrato de capacidad única o sin franjas."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/analitica/consumo-periodo/planta-durax"
        return httpx.Response(
            200,
            json={
                "planta_id": "planta-durax",
                "periodo_desde": "2026-10-01T00:00:00Z",
                "periodo_hasta": "2026-10-31T23:59:59Z",
                "energia_activa_total_kwh": 85000.0,
                "energia_reactiva_total_kvarh": 22000.0,
                "energia_punta_kwh": None,
                "energia_resto_kwh": None,
                "energia_valle_kwh": None,
                "factor_potencia_medio": 0.97,
                "estado_franjas": "franjas_no_configuradas",
                "distribuidora": "edesur",
                "tarifa": "T3-MT",
                "dispositivos_involucrados": ["dev-tgbt-usina", "dev-tgbt-horno"],
                "descargo_tecnico": "Planta bajo contrato de capacidad única.",
            },
        )

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    res = await datamaq_reportar_consumo_periodo(planta_id="planta-durax")

    assert res["planta_id"] == "planta-durax"
    assert res["estado_franjas"] == "franjas_no_configuradas"
    assert res["energia_activa_total_kwh"] == 85000.0
    assert res["energia_punta_kwh"] is None
    assert res["energia_resto_kwh"] is None
    assert res["energia_valle_kwh"] is None


@pytest.mark.asyncio
async def test_datamaq_reportar_consumo_periodo_error_404():
    """Valida que una planta inexistente lance RuntimeError con detalle 404."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Planta inexistente no encontrada."})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    with pytest.raises(RuntimeError, match=r"Error 404.*no existe"):
        await datamaq_reportar_consumo_periodo(planta_id="inexistente")


@pytest.mark.asyncio
async def test_datamaq_consultar_alertas_exito_aislamiento_y_enriquecimiento():
    """Valida enriquecimiento con dispositivo_tag y aislamiento multi-tenant en alertas."""

    def handler(request: httpx.Request) -> httpx.Response:
        ruta = request.url.path
        if ruta == "/api/v1/dispositivos":
            return httpx.Response(
                200,
                json=[
                    {"id": "dev-tgbt", "ubicacion_tag": "TGBT Principal"},
                    {"id": "dev-horno", "ubicacion_tag": "Horno Fusor"},
                ],
            )
        if ruta == "/api/v1/alertas":
            assert request.url.params.get("planta_id") == "planta-durax"
            assert request.url.params.get("solo_abiertas") == "true"
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 1,
                        "dispositivo_id": "dev-tgbt",
                        "tipo_alerta": "TI_INVERTIDO",
                        "severidad": "CRITICAL",
                        "mensaje": "Fase invertida",
                    },
                    {
                        "id": 2,
                        "dispositivo_id": "dev-externo",
                        "tipo_alerta": "BAJO_FACTOR_POTENCIA",
                        "severidad": "WARNING",
                        "mensaje": "Alerta de otra planta no aislada",
                    },
                    {
                        "id": 3,
                        "dispositivo_id": "dev-horno",
                        "tipo_alerta": "TENSION_FUERA_DE_RANGO",
                        "severidad": "WARNING",
                        "mensaje": "Tensión 425V fuera de rango",
                    },
                ],
            )
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    res = await datamaq_consultar_alertas(planta_id="planta-durax", solo_abiertas=True)

    assert len(res) == 2
    assert res[0]["id"] == 1
    assert res[0]["dispositivo_tag"] == "TGBT Principal"
    assert res[0]["planta_id"] == "planta-durax"
    assert res[1]["id"] == 3
    assert res[1]["dispositivo_tag"] == "Horno Fusor"
    assert res[1]["planta_id"] == "planta-durax"
    # dev-externo debe haber sido filtrado por aislamiento
    assert all(a["dispositivo_id"] != "dev-externo" for a in res)


@pytest.mark.asyncio
async def test_datamaq_consultar_alertas_solo_abiertas_false():
    """Valida paso del parámetro solo_abiertas=False hacia la API."""
    recibido: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        ruta = request.url.path
        if ruta == "/api/v1/dispositivos":
            return httpx.Response(200, json=[{"id": "dev-1", "nombre": "Medidor Entrada"}])
        if ruta == "/api/v1/alertas":
            recibido["solo_abiertas"] = str(request.url.params.get("solo_abiertas"))
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 10,
                        "dispositivo_id": "dev-1",
                        "tipo_alerta": "DISPOSITIVO_OFFLINE",
                        "resuelta_en": "2026-11-20T10:00:00Z",
                    }
                ],
            )
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    res = await datamaq_consultar_alertas(planta_id="planta-1", solo_abiertas=False)

    assert recibido.get("solo_abiertas") == "false"
    assert len(res) == 1
    assert res[0]["dispositivo_tag"] == "Medidor Entrada"


@pytest.mark.asyncio
async def test_datamaq_consultar_alertas_sin_dispositivos_devuelve_vacio():
    """Valida retorno defensivo de lista vacía si la planta no tiene medidores registrados."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[])
        return httpx.Response(500, json={"error": "No debió llamarse"})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    res = await datamaq_consultar_alertas(planta_id="planta-vacia")
    assert res == []


@pytest.mark.asyncio
async def test_datamaq_consultar_alertas_error_404_planta_inexistente():
    """Valida que una planta inexistente arroje RuntimeError 404."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Planta no encontrada"})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    with pytest.raises(RuntimeError, match=r"Error 404.*no existe"):
        await datamaq_consultar_alertas(planta_id="planta-fantasma")


@pytest.mark.asyncio
async def test_datamaq_consultar_penalizaciones_exito_default_7_dias():
    """Valida llamada exitosa por defecto a 7 días y enriquecimiento normativo."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/analitica/penalizaciones/planta"
        assert request.url.params.get("planta_id") == "planta-durax"
        assert request.url.params.get("periodo_dias") == "7"
        return httpx.Response(
            200,
            json={
                "planta_id": "planta-durax",
                "periodo_dias": 7,
                "disponible": True,
                "intervalos_bajo_fp_count": 42,
                "horas_bajo_fp": 10.5,
                "penalizacion_estimada_ars": 38500.0,
                "moneda": "ARS",
                "timestamp_calculo": "2026-11-20T12:00:00Z",
            },
        )

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    res = await datamaq_consultar_penalizaciones(planta_id="planta-durax")

    assert res["planta_id"] == "planta-durax"
    assert res["periodo_dias"] == 7
    assert res["disponible"] is True
    assert res["penalizacion_estimada_ars"] == 38500.0
    assert res["horas_bajo_fp"] == 10.5
    assert "ENRE 628/2024" in res["descargo_tecnico"]


@pytest.mark.asyncio
async def test_datamaq_consultar_penalizaciones_periodo_personalizado_y_facturacion():
    """Valida paso de ventana personalizada (14 días) y período de facturación AAAA-MM."""
    params_recibidos: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/analitica/penalizaciones/planta"
        params_recibidos.update(dict(request.url.params))
        return httpx.Response(
            200,
            json={
                "planta_id": "planta-durax",
                "periodo_dias": 14,
                "periodo_facturacion": "2026-10",
                "disponible": True,
                "distribuidora": "edesur",
                "tarifa": "T3-MT",
                "penalizacion_estimada_ars": 72000.0,
            },
        )

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    res = await datamaq_consultar_penalizaciones(
        planta_id="planta-durax", periodo_dias=14, periodo_facturacion="2026-10"
    )

    assert params_recibidos.get("periodo_dias") == "14"
    assert params_recibidos.get("periodo_facturacion") == "2026-10"
    assert res["distribuidora"] == "edesur"
    assert res["tarifa"] == "T3-MT"
    assert res["penalizacion_estimada_ars"] == 72000.0


def test_datamaq_consultar_penalizaciones_validacion_rango_dias():
    """Valida rechazo sincrónico si periodo_dias está fuera del rango [1, 30]."""
    import pytest

    with pytest.raises(ValueError, match=r"periodo_dias debe estar comprendido entre 1 y 30"):
        import asyncio

        asyncio.run(datamaq_consultar_penalizaciones(planta_id="planta-durax", periodo_dias=0))

    with pytest.raises(ValueError, match=r"periodo_dias debe estar comprendido entre 1 y 30"):
        import asyncio

        asyncio.run(datamaq_consultar_penalizaciones(planta_id="planta-durax", periodo_dias=31))


@pytest.mark.asyncio
async def test_datamaq_consultar_penalizaciones_error_404_planta_inexistente():
    """Valida manejo de error 404 al consultar penalizaciones de una planta inexistente."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Planta no encontrada"})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    with pytest.raises(RuntimeError, match=r"Error 404.*no existe"):
        await datamaq_consultar_penalizaciones(planta_id="inexistente")


def _lectura_potencia(registrado_en: str, p_w: float, q_var: float, fp: float) -> dict[str, Any]:
    return {
        "registrado_en": registrado_en,
        "potencia_activa_total_W": p_w,
        "potencia_reactiva_total_VAR": q_var,
        "factor_potencia_total": fp,
        "fase_r": {"net_active_power_W": p_w / 3.0},
        "fase_s": {"net_active_power_W": p_w / 3.0},
        "fase_t": {"net_active_power_W": p_w / 3.0},
    }


def _handler_potencia_server(
    lecturas_por_id: dict[str, Any],
    errores: set[str] | None = None,
    alertas: list[dict[str, Any]] | None = None,
):
    errores = errores or set()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/dispositivos":
            assert request.url.params.get("planta_id") == "planta-pacheco"
            return httpx.Response(200, json=[{"id": dev} for dev in lecturas_por_id])
        if request.url.path == "/api/v1/alertas":
            assert request.url.params.get("solo_abiertas") == "true"
            return httpx.Response(200, json=alertas or [])
        prefijo = "/api/v1/telemetria/instantaneous/"
        assert request.url.path.startswith(prefijo)
        dev = request.url.path[len(prefijo) :]
        assert request.url.params.get("granularity") == "5m"
        if dev in errores:
            return httpx.Response(404, json={"detail": "no existe"})
        return httpx.Response(200, json=lecturas_por_id[dev])

    return handler


def _rafaga_potencia(desde_seg: int, n: int, p_w: float, q_var: float) -> list[dict[str, Any]]:
    return [_lectura_potencia(f"2026-10-10T12:05:{(desde_seg + 7 * i) % 60:02d}Z", p_w, q_var, 0.95) for i in range(n)]


def test_advertencias_calidad_solo_marca_alertas_de_ti_y_signo_abiertas_de_la_planta():
    """#31: TI_INVERTIDO, TI_DESCONECTADO y POTENCIA_NEGATIVA invalidan el agregado. Otras alertas y medidores ajenos no."""
    alertas = [
        {"dispositivo_id": "m369", "tipo_alerta": "POTENCIA_NEGATIVA", "mensaje": "P negativa"},
        {"dispositivo_id": "m1", "tipo_alerta": "BAJO_FACTOR_POTENCIA", "mensaje": "FP bajo"},
        {"dispositivo_id": "ajeno", "tipo_alerta": "TI_INVERTIDO", "mensaje": "otra planta"},
    ]
    advertencias = _advertencias_calidad(alertas, {"m369": "TGBT Trafo 2", "m1": "TGBT General"})
    assert advertencias == [
        {
            "dispositivo_id": "m369",
            "dispositivo_tag": "TGBT Trafo 2",
            "tipo_alerta": "POTENCIA_NEGATIVA",
            "mensaje": "P negativa",
        }
    ]


def test_cobertura_fases_no_cuenta_la_fase_sin_medir_como_cero():
    """#31: un medidor de dos fases (R y S) informa T como faltante con 0 % de cobertura, sin contarla dentro de las medidas."""
    lecturas = [
        {
            "fase_r": {"net_active_power_W": 10_000.0},
            "fase_s": {"net_active_power_W": 9_000.0},
            "fase_t": {"net_active_power_W": None},
        },
        {
            "fase_r": {"net_active_power_W": 11_000.0},
            "fase_s": {"net_active_power_W": None},
            "fase_t": {"net_active_power_W": None},
        },
    ]
    cobertura = _cobertura_fases(lecturas)
    assert cobertura["muestras"] == 2
    assert cobertura["cobertura_fase_pct"] == {"R": 100.0, "S": 50.0, "T": 0.0}
    assert cobertura["fases_medidas"] == ["R", "S"]
    assert cobertura["fases_faltantes"] == ["T"]


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_suma_dispositivos_por_bucket():
    """La planta suma P y Q de sus dispositivos por bucket de 5 min, no promedia dispositivos sueltos."""
    lecturas = {
        "d1": [
            _lectura_potencia("2026-10-10T12:00:00Z", 100_000.0, 50_000.0, 0.89),
            _lectura_potencia("2026-10-10T12:05:00Z", 120_000.0, 60_000.0, 0.93),
        ],
        "d2": [_lectura_potencia("2026-10-10T12:00:30Z", 50_000.0, 30_000.0, 0.91)],
    }
    set_client(
        httpx.AsyncClient(
            transport=httpx.MockTransport(_handler_potencia_server(lecturas)), base_url="http://datamaq.local"
        )
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["dispositivos_consultados"] == 2
    assert resumen["dispositivos_con_error"] == []
    assert resumen["puntos_medicion_count"] == 2
    assert resumen["potencia_activa_promedio_kw"] == 135.0
    assert resumen["potencia_activa_max_kw"] == 150.0
    assert resumen["potencia_reactiva_promedio_kvar"] == 70.0
    assert resumen["potencia_reactiva_max_kvar"] == 80.0
    assert resumen["factor_potencia_promedio"] == pytest.approx(0.888, abs=1e-3)
    assert resumen["cobertura_puntos_pct"] == 0.7
    assert resumen["advertencia_datos"] == "Datos incompletos (<80% de cobertura)"


@pytest.mark.asyncio
async def test_potencia_reciente_advierte_medidor_en_signo_invertido():
    """#31 criterio 1: un medidor con alerta POTENCIA_NEGATIVA abierta aparece en advertencias_calidad."""
    lecturas = {
        "m369": [_lectura_potencia("2026-10-10T12:00:00Z", -33_000.0, 0.0, 0.0)],
        "m1": [_lectura_potencia("2026-10-10T12:00:00Z", 50_000.0, 20_000.0, 0.93)],
    }
    alertas = [
        {
            "id": 7,
            "dispositivo_id": "m369",
            "tipo_alerta": "POTENCIA_NEGATIVA",
            "mensaje": "Potencia activa negativa sostenida",
            "esta_resuelta": False,
        }
    ]
    set_client(
        httpx.AsyncClient(
            transport=httpx.MockTransport(_handler_potencia_server(lecturas, alertas=alertas)),
            base_url="http://datamaq.local",
        )
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert [a["dispositivo_id"] for a in resumen["advertencias_calidad"]] == ["m369"]
    assert resumen["advertencias_calidad"][0]["tipo_alerta"] == "POTENCIA_NEGATIVA"


@pytest.mark.asyncio
async def test_potencia_reciente_informa_la_fase_faltante_de_un_medidor_de_dos_fases():
    """#31 criterio 2: Trafo 2 mide solo R y S. El detalle por medidor marca T como faltante con 0 %, sin contarla como cero."""

    def lectura_bifasica(registrado_en: str) -> dict[str, Any]:
        return {
            "registrado_en": registrado_en,
            "potencia_activa_total_W": 40_000.0,
            "potencia_reactiva_total_VAR": 10_000.0,
            "factor_potencia_total": 0.97,
            "fase_r": {"net_active_power_W": 20_000.0},
            "fase_s": {"net_active_power_W": 20_000.0},
            "fase_t": {"net_active_power_W": None},
        }

    lecturas = {"m369": [lectura_bifasica("2026-10-10T12:00:00Z"), lectura_bifasica("2026-10-10T12:05:00Z")]}
    set_client(
        httpx.AsyncClient(
            transport=httpx.MockTransport(_handler_potencia_server(lecturas)), base_url="http://datamaq.local"
        )
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    (medidor,) = resumen["medidores"]
    assert medidor["dispositivo_id"] == "m369"
    assert medidor["fases_medidas"] == ["R", "S"]
    assert medidor["fases_faltantes"] == ["T"]
    assert medidor["cobertura_fase_pct"] == {"R": 100.0, "S": 100.0, "T": 0.0}
    assert resumen["advertencias_calidad"] == []


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_no_suma_las_lecturas_del_mismo_medidor_en_un_bucket():
    """#18: /instantaneous antepone las lecturas crudas del buffer en vivo, que caen todas en el último bucket."""
    lecturas = {
        "d1": [
            _lectura_potencia("2026-10-10T12:00:00Z", 570_280.0, 180_000.0, 0.95),
            *_rafaga_potencia(0, 40, 570_280.0, 180_000.0),
        ]
    }
    set_client(
        httpx.AsyncClient(
            transport=httpx.MockTransport(_handler_potencia_server(lecturas)), base_url="http://datamaq.local"
        )
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["potencia_activa_max_kw"] == 570.28
    assert resumen["potencia_activa_promedio_kw"] == 570.28
    assert resumen["potencia_reactiva_max_kvar"] == 180.0


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_calculo_vectorial_fp():
    """Un bucket con Medidor 1 (P=100kW, Q=0kvar, FP=1.0) y Medidor 2 (P=0kW, Q=100kvar, FP=0.0)."""
    lecturas = {
        "m1": [_lectura_potencia("2026-10-10T12:00:00Z", 100_000.0, 0.0, 1.0)],
        "m2": [_lectura_potencia("2026-10-10T12:00:00Z", 0.0, 100_000.0, 0.0)],
    }
    set_client(
        httpx.AsyncClient(
            transport=httpx.MockTransport(_handler_potencia_server(lecturas)), base_url="http://datamaq.local"
        )
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["factor_potencia_promedio"] == pytest.approx(0.707, abs=1e-3)


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_cobertura_adecuada_sin_advertencia():
    """Con cobertura >= 80%, no debe incluir advertencia_datos."""
    lecturas_d1 = [_lectura_potencia(f"2026-10-10T12:{i * 5:02d}:00Z", 50_000.0, 20_000.0, 0.93) for i in range(10)]
    set_client(
        httpx.AsyncClient(
            transport=httpx.MockTransport(_handler_potencia_server({"d1": lecturas_d1})),
            base_url="http://datamaq.local",
        )
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=1)
    assert resumen["cobertura_puntos_pct"] == 83.3
    assert "advertencia_datos" not in resumen


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_dispositivo_con_error_no_corta():
    """Un dispositivo que responde 404 se reporta y no tumba la consulta de la planta."""
    lecturas = {"d1": [_lectura_potencia("2026-10-10T12:00:00Z", 80_000.0, 40_000.0, 0.9)], "d2": []}
    handler = _handler_potencia_server(lecturas, errores={"d2"})
    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["dispositivos_con_error"] == ["d2"]
    assert resumen["potencia_activa_promedio_kw"] == 80.0


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_planta_sin_dispositivos():
    set_client(
        httpx.AsyncClient(transport=httpx.MockTransport(_handler_potencia_server({})), base_url="http://datamaq.local")
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["dispositivos_consultados"] == 0
    assert resumen["puntos_medicion_count"] == 0
    assert resumen["potencia_activa_promedio_kw"] is None


def test_datamaq_consultar_potencia_reciente_validacion_rango_horas():
    """Valida rechazo sincrónico si horas está fuera de [1, 720]."""
    import asyncio

    import pytest

    with pytest.raises(ValueError, match=r"horas debe estar comprendido entre 1 y 720"):
        asyncio.run(datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=0))

    with pytest.raises(ValueError, match=r"horas debe estar comprendido entre 1 y 720"):
        asyncio.run(datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=721))


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_error_404_planta_inexistente():
    """Valida manejo de error 404 al consultar una planta inexistente."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Planta inexistente"})

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    with pytest.raises(RuntimeError, match=r"Error 404.*no existe"):
        await datamaq_consultar_potencia_reciente(planta_id="inexistente")


@pytest.mark.asyncio
async def test_datamaq_diagnosticar_anomalias_electricas_degradada():
    """Prueba el diagnóstico de desbalance de fases y anomalías de tensión/corriente degradadas."""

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
        if "/api/v1/alertas" in request.url.path:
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
    assert "descargo_tecnico" in diag


@pytest.mark.asyncio
async def test_datamaq_diagnosticar_anomalias_electricas_normal():
    """Prueba diagnóstico cuando todas las variables están dentro de los rangos nominales."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "/telemetria/instantaneous/" in request.url.path:
            return httpx.Response(
                200,
                json=[
                    {
                        "voltage_a": 220.0,
                        "voltage_b": 220.5,
                        "voltage_c": 219.5,
                        "current_a": 50.0,
                        "current_b": 50.2,
                        "current_c": 49.8,
                    }
                ],
            )
        if "/api/v1/alertas" in request.url.path:
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    diag = await datamaq_diagnosticar_anomalias_electricas("medidor-ok", horas=12)

    assert diag["dispositivo_id"] == "medidor-ok"
    assert diag["muestras_analizadas"] == 1
    assert diag["supera_umbral_critico_15_pct"] is False
    assert diag["anomalias_sobretension_count"] == 0
    assert diag["anomalias_subtension_count"] == 0
    assert diag["alertas_abiertas_count"] == 0
    assert "normal" in diag["diagnostico"].lower()


@pytest.mark.asyncio
async def test_datamaq_diagnosticar_anomalias_electricas_sin_datos():
    """Prueba manejo defensivo cuando no hay lecturas registradas."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "/telemetria/instantaneous/" in request.url.path:
            return httpx.Response(200, json=[])
        if "/api/v1/alertas" in request.url.path:
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    diag = await datamaq_diagnosticar_anomalias_electricas("medidor-vacio", horas=24)

    assert diag["muestras_analizadas"] == 0
    assert "sin lecturas" in diag["diagnostico"].lower()


def test_datamaq_diagnosticar_anomalias_electricas_validacion_horas():
    """Valida rechazo sincrónico si horas está fuera de [1, 720]."""
    import asyncio

    with pytest.raises(ValueError, match=r"horas debe estar comprendido entre 1 y 720"):
        asyncio.run(datamaq_diagnosticar_anomalias_electricas("medidor-1", horas=0))

    with pytest.raises(ValueError, match=r"horas debe estar comprendido entre 1 y 720"):
        asyncio.run(datamaq_diagnosticar_anomalias_electricas("medidor-1", horas=721))


@pytest.mark.asyncio
async def test_datamaq_diagnosticar_anomalias_electricas_fallo_telemetria_defensivo():
    """Prueba que un fallo en el endpoint de telemetría retorna advertencia sin excepción."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "/telemetria/instantaneous/" in request.url.path:
            return httpx.Response(500, json={"detail": "Error interno"})
        if "/api/v1/alertas" in request.url.path:
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    diag = await datamaq_diagnosticar_anomalias_electricas("medidor-error", horas=24)

    assert diag["muestras_analizadas"] == 0
    assert "advertencia_telemetria" in diag


# ==============================================================================
# Herramientas de Facturación Oficial y Auditoría Contable (Tools #9 y #10)
# ==============================================================================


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


def test_datamaq_consultar_facturas_distribuidora_validaciones():
    """Valida rechazo sincrónico ante planta_id vacío o anio fuera de rango."""
    import asyncio

    with pytest.raises(ValueError, match=r"planta_id no puede ser vacío"):
        asyncio.run(datamaq_consultar_facturas_distribuidora(""))

    with pytest.raises(ValueError, match=r"planta_id no puede ser vacío"):
        asyncio.run(datamaq_consultar_facturas_distribuidora("   "))

    with pytest.raises(ValueError, match=r"anio debe ser un año calendario"):
        asyncio.run(datamaq_consultar_facturas_distribuidora("durax", anio=1999))

    with pytest.raises(ValueError, match=r"anio debe ser un año calendario"):
        asyncio.run(datamaq_consultar_facturas_distribuidora("durax", anio=2101))


@pytest.mark.asyncio
async def test_datamaq_consultar_facturas_distribuidora_respuesta_vacia():
    """Prueba manejo cuando no hay facturas registradas en la planta."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    facturas = await datamaq_consultar_facturas_distribuidora("planta-nueva")
    assert facturas == []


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
    assert "descargo_normativo" in res_exacto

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


def test_datamaq_auditar_balance_factura_valores_por_defecto():
    """Valida funcionamiento con recargos e impuestos omitidos (0.0 por defecto)."""
    res = datamaq_auditar_balance_factura(
        total_facturado_ars=800.00,
        cargo_potencia_ars=300.00,
        cargo_energia_ars=500.00,
    )
    assert res["cuadra"] is True
    assert res["discrepancia_ars"] == 0.0
    assert res["detalle"]["recargo_exceso_ars"] == 0.0
    assert res["detalle"]["penalizacion_reactiva_ars"] == 0.0
    assert res["detalle"]["otros_impuestos_ars"] == 0.0
