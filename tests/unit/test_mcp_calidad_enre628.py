"""tests/unit/test_mcp_calidad_enre628.py — Pruebas unitarias para la Tool #4 FastMCP.

Valida la certificación y promoción de `datamaq_consultar_calidad_enre628` bajo los
5 Pilares Industriales:
1. Semáforo normativo Res. ENRE 628/2024 (Verde, Amarillo, Rojo).
2. Unidades físicas e integridad de contratos (cos φ adimensional, ARS, horas).
3. Fallback y tolerancia ante falta de mediciones de telemetría.
4. Manejo defensivo de errores HTTP (404/500/vacío) sin propagar excepciones 500 al cliente MCP.
5. Descargo normativo y blindaje de trazabilidad.
"""

import httpx
import pytest

from tools.mcp.server import datamaq_consultar_calidad_enre628, set_client


@pytest.fixture(autouse=True)
def limpiar_cliente():
    """Restaura el cliente HTTP tras cada test."""
    yield
    set_client(None)


@pytest.mark.asyncio
async def test_calidad_enre628_caso_verde():
    """Valida Caso Verde: cos φ >= 0.95 (cumplimiento normativo y libre de penalización)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/penalizaciones/planta":
            return httpx.Response(200, json={"penalizacion_estimada_ars": 0.0, "horas_bajo_fp": 0.0})
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[{"id": "med-1", "ubicacion_tag": "TGBT"}])
        if request.url.path.startswith("/api/v1/telemetria/"):
            return httpx.Response(
                200,
                json=[{"power_factor": 0.98}],
            )
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))
    res = await datamaq_consultar_calidad_enre628("planta-verde")

    assert res["planta_id"] == "planta-verde"
    assert res["normativa"] == "Res. ENRE 628/2024"
    assert res["zona_semaforo"] == "Verde"
    assert res["estado"] == "Optimo"
    assert res["fp_reciente"] == 0.98
    assert res["recargo_proyectado_ars"] == 0.0
    assert res["horas_bajo_fp"] == 0.0
    assert "cumplimiento" in res["acciones_recomendadas"].lower()
    assert "descargo_normativo" in res
    assert "cuadros vigentes" in res["descargo_normativo"].lower()


@pytest.mark.asyncio
async def test_calidad_enre628_caso_amarillo():
    """Valida Caso Amarillo: 0.85 <= cos φ < 0.95 (zona preventiva de apercibimiento)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/penalizaciones/planta":
            return httpx.Response(200, json={"penalizacion_estimada_ars": 0.0, "horas_bajo_fp": 15.0})
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[{"id": "med-2", "ubicacion_tag": "TGBT"}])
        if request.url.path.startswith("/api/v1/telemetria/"):
            return httpx.Response(
                200,
                json=[{"power_factor": 0.91}],
            )
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))
    res = await datamaq_consultar_calidad_enre628("planta-amarilla")

    assert res["zona_semaforo"] == "Amarillo"
    assert res["estado"] == "Alerta Preventiva"
    assert res["fp_reciente"] == 0.91
    assert "rango intermedio" in res["acciones_recomendadas"].lower()
    assert res["horas_bajo_fp"] == 15.0
    assert "descargo_normativo" in res


@pytest.mark.asyncio
async def test_calidad_enre628_caso_rojo():
    """Valida Caso Rojo: cos φ < 0.85 (zona de penalización contractual activa)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/penalizaciones/planta":
            return httpx.Response(200, json={"penalizacion_estimada_ars": 450000.0, "horas_bajo_fp": 110.5})
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[{"id": "med-3", "ubicacion_tag": "TGBT"}])
        if request.url.path.startswith("/api/v1/telemetria/"):
            return httpx.Response(
                200,
                json=[{"power_factor": 0.79}],
            )
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))
    res = await datamaq_consultar_calidad_enre628("planta-roja")

    assert res["zona_semaforo"] == "Rojo"
    assert res["estado"] == "Penalizacion Activa"
    assert res["fp_reciente"] == 0.79
    assert res["recargo_proyectado_ars"] == 450000.0
    assert res["horas_bajo_fp"] == 110.5
    assert "urgente" in res["acciones_recomendadas"].lower()
    assert "descargo_normativo" in res


@pytest.mark.asyncio
async def test_calidad_enre628_fallback_penalizaciones_con_horas_bajo():
    """Valida fallback normativo a penalizaciones cuando no hay telemetría reciente y horas_bajo > 0."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/penalizaciones/planta":
            return httpx.Response(200, json={"penalizacion_estimada_ars": 180000.0, "horas_bajo_fp": 48.0})
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))
    res = await datamaq_consultar_calidad_enre628("planta-sin-telemetria")

    assert res["zona_semaforo"] == "Rojo"
    assert res["estado"] == "Penalizacion Activa"
    assert res["fp_reciente"] == 0.80
    assert res["recargo_proyectado_ars"] == 180000.0
    assert res["horas_bajo_fp"] == 48.0
    assert "advertencia" in res
    assert "historial de penalizaciones" in res["advertencia"].lower()


@pytest.mark.asyncio
async def test_calidad_enre628_fallback_penalizaciones_sin_horas_bajo():
    """Valida fallback normativo a penalizaciones cuando no hay telemetría y horas_bajo == 0."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/penalizaciones/planta":
            return httpx.Response(200, json={"penalizacion_estimada_ars": 0.0, "horas_bajo_fp": 0.0})
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))
    res = await datamaq_consultar_calidad_enre628("planta-sin-telemetria-ok")

    assert res["zona_semaforo"] == "Verde"
    assert res["estado"] == "Optimo"
    assert res["fp_reciente"] == 0.96
    assert "advertencia" in res


@pytest.mark.asyncio
async def test_calidad_enre628_sin_datos_totales():
    """Valida respuesta defensiva y estructurada cuando la planta no tiene mediciones ni penalizaciones."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/penalizaciones/planta":
            return httpx.Response(200, json={})
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))
    res = await datamaq_consultar_calidad_enre628("planta-vacia")

    assert res["zona_semaforo"] == "Sin datos"
    assert res["estado"] == "Sin datos suficientes"
    assert res["fp_reciente"] is None
    assert "advertencia" in res
    assert "descargo_normativo" in res


@pytest.mark.asyncio
async def test_calidad_enre628_manejo_defensivo_error_404_penalizaciones():
    """Valida que un 404 en el endpoint de penalizaciones no propague excepción 500 al cliente MCP."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/penalizaciones/planta":
            return httpx.Response(404, json={"detail": "Planta no encontrada"})
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[{"id": "med-1", "ubicacion_tag": "TGBT"}])
        if request.url.path.startswith("/api/v1/telemetria/"):
            return httpx.Response(
                200,
                json=[{"power_factor": 0.97}],
            )
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))
    res = await datamaq_consultar_calidad_enre628("planta-404-penal")

    assert res["zona_semaforo"] == "Verde"
    assert res["fp_reciente"] == 0.97
    assert "advertencia" in res
    assert "penalizaciones" in res["advertencia"].lower()


@pytest.mark.asyncio
async def test_calidad_enre628_calculo_vectorial_con_timestamps():
    """Valida el cálculo vectorial preciso de factor de potencia a partir de buckets de P y Q."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/penalizaciones/planta":
            return httpx.Response(200, json={"penalizacion_estimada_ars": 0.0, "horas_bajo_fp": 0.0})
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[{"id": "med-vec", "ubicacion_tag": "Principal"}])
        if request.url.path.startswith("/api/v1/telemetria/"):
            # P = 95000 W, Q = 31200 VAR -> S = sqrt(95000^2 + 31200^2) = 100000 VA -> FP = 0.95
            return httpx.Response(
                200,
                json=[
                    {
                        "registrado_en": "2026-11-15T00:00:00Z",
                        "potencia_activa_total_W": 95000.0,
                        "potencia_reactiva_total_VAR": 31200.0,
                    }
                ],
            )
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))
    res = await datamaq_consultar_calidad_enre628("planta-vectorial")

    assert res["zona_semaforo"] == "Verde"
    assert res["estado"] == "Optimo"
    assert res["fp_reciente"] == 0.95
