"""tools/mcp/test_server.py — Pruebas unitarias para el Servidor MCP DataMaq."""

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
    datamaq_analizar_capacitores,
    datamaq_auditar_balance_factura,
    datamaq_consultar_alertas,
    datamaq_consultar_calidad_enre628,
    datamaq_consultar_facturas_distribuidora,
    datamaq_consultar_penalizaciones,
    datamaq_consultar_potencia_reciente,
    datamaq_diagnosticar_anomalias_electricas,
    datamaq_listar_plantas,
    datamaq_optimizar_capacidad_convenida,
    mcp,
    set_client,
)


@pytest.fixture(autouse=True)
def limpiar_cliente():
    """Restaura el estado del cliente HTTP tras cada prueba."""
    yield
    set_client(None)


def test_herramientas_registradas():
    """Valida que las 10 herramientas de diagnóstico y auditoría requeridas estén registradas."""
    tools = mcp._tool_manager.list_tools()
    nombres_herramientas = {t.name for t in tools}

    esperadas = {
        "datamaq_listar_plantas",
        "datamaq_consultar_alertas",
        "datamaq_analizar_capacitores",
        "datamaq_consultar_penalizaciones",
        "datamaq_consultar_potencia_reciente",
        "datamaq_optimizar_capacidad_convenida",
        "datamaq_consultar_facturas_distribuidora",
        "datamaq_auditar_balance_factura",
        "datamaq_consultar_calidad_enre628",
        "datamaq_diagnosticar_anomalias_electricas",
    }
    assert esperadas.issubset(nombres_herramientas), f"Faltan herramientas: {esperadas - nombres_herramientas}"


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
async def test_datamaq_consultar_alertas():
    """Prueba datamaq_consultar_alertas con filtros de planta, enriquecimiento y salvaguarda."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/dispositivos":
            assert request.url.params.get("planta_id") == "planta-pacheco"
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "medidor-01",
                        "ubicacion_tag": "TGBT General",
                        "nombre": "Medidor Principal",
                        "planta_id": "planta-pacheco",
                    }
                ],
            )
        if request.url.path == "/api/v1/alertas":
            assert request.url.params.get("planta_id") == "planta-pacheco"
            assert request.url.params.get("solo_abiertas") == "true"
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 101,
                        "dispositivo_id": "medidor-01",
                        "tipo_alerta": "BAJO_FACTOR_POTENCIA",
                        "severidad": "WARNING",
                        "mensaje": "Factor de potencia por debajo de 0.85 sostenido",
                        "esta_resuelta": False,
                    },
                    {
                        "id": 999,
                        "dispositivo_id": "medidor-ajeno",
                        "tipo_alerta": "TENSION_ALTA",
                        "severidad": "CRITICAL",
                        "mensaje": "Alerta que no pertenece a planta-pacheco",
                        "esta_resuelta": False,
                    },
                ],
            )
        return httpx.Response(404, json={"detail": "Not found"})

    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://datamaq.local",
    )
    set_client(mock_client)

    alertas = await datamaq_consultar_alertas(planta_id="planta-pacheco", solo_abiertas=True)

    assert len(alertas) == 1
    assert alertas[0]["id"] == 101
    assert alertas[0]["tipo_alerta"] == "BAJO_FACTOR_POTENCIA"
    assert alertas[0]["planta_id"] == "planta-pacheco"
    assert alertas[0]["dispositivo_tag"] == "TGBT General"


@pytest.mark.asyncio
async def test_datamaq_analizar_capacitores():
    """Prueba datamaq_analizar_capacitores retornando cálculo SSOT de compensación."""
    base = _handler_potencia({})

    def handler(request: httpx.Request) -> httpx.Response:
        # Las rutas de medidores (dispositivos, alertas, instantáneas) las responde el mock común (#31).
        if request.url.path != "/api/v1/analitica/banco-capacitores/planta":
            return base(request)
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
                "fecha_calculo": "2026-10-10T12:00:00Z",
            },
        )

    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://datamaq.local",
    )
    set_client(mock_client)

    resultado = await datamaq_analizar_capacitores(planta_id="planta-pacheco", periodo_dias=30)

    assert resultado["planta_id"] == "planta-pacheco"
    assert resultado["banco_comercial_sugerido_kvar"] == 25.0
    assert resultado["escalones_sugeridos_kvar"] == [10.0, 15.0]
    assert resultado["fp_promedio"] == 0.88


def _handler_banco(lecturas: dict[str, Any], alertas: list[dict[str, Any]] | None = None):
    """Mock del análisis de banco de capacitores (kVAr fijo) sobre la planta de _handler_potencia (#31)."""
    base = _handler_potencia(lecturas, alertas=alertas)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/v1/analitica/banco-capacitores/planta":
            return base(request)
        return httpx.Response(200, json={"planta_id": "planta-pacheco", "qc_necesaria_kvar": 21.6})

    return handler


@pytest.mark.asyncio
async def test_analizar_capacitores_advierte_medidor_en_signo_invertido():
    """#31 criterio 1: el kVAr recomendado llega con la advertencia si un medidor tiene POTENCIA_NEGATIVA abierta.
    Sin esto, el caso del 369 (P negativa del 6 al 13 de octubre) alimentaría una recomendación de capacitores."""
    lecturas = {"m369": [_lectura("2026-10-10T12:00:00Z", -33_000.0, 0.0, 0.0)]}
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
            transport=httpx.MockTransport(_handler_banco(lecturas, alertas)), base_url="http://datamaq.local"
        )
    )
    resultado = await datamaq_analizar_capacitores(planta_id="planta-pacheco", periodo_dias=30)
    assert resultado["qc_necesaria_kvar"] == 21.6
    assert [a["dispositivo_id"] for a in resultado["advertencias_calidad"]] == ["m369"]


@pytest.mark.asyncio
async def test_analizar_capacitores_informa_la_fase_faltante_de_un_medidor_de_dos_fases():
    """#31 criterio 2: el detalle por medidor de analizar_capacitores marca la fase T como faltante, sin contarla como cero."""
    lectura = {
        "registrado_en": "2026-10-10T12:00:00Z",
        "potencia_activa_total_W": 40_000.0,
        "potencia_reactiva_total_VAR": 10_000.0,
        "factor_potencia_total": 0.97,
        "fase_r": {"net_active_power_W": 20_000.0},
        "fase_s": {"net_active_power_W": 20_000.0},
        "fase_t": {"net_active_power_W": None},
    }
    set_client(
        httpx.AsyncClient(
            transport=httpx.MockTransport(_handler_banco({"m369": [lectura]})), base_url="http://datamaq.local"
        )
    )
    resultado = await datamaq_analizar_capacitores(planta_id="planta-pacheco", periodo_dias=30)
    (medidor,) = resultado["medidores"]
    assert medidor["fases_medidas"] == ["R", "S"]
    assert medidor["fases_faltantes"] == ["T"]
    assert resultado["qc_necesaria_kvar"] == 21.6


@pytest.mark.asyncio
async def test_datamaq_consultar_penalizaciones():
    """Prueba datamaq_consultar_penalizaciones con recargos calculados."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/analitica/penalizaciones/planta"
        assert request.url.params.get("planta_id") == "planta-pacheco"
        assert request.url.params.get("periodo_dias") == "7"
        return httpx.Response(
            200,
            json={
                "planta_id": "planta-pacheco",
                "periodo_dias": 7,
                "intervalos_bajo_fp_count": 58,
                "horas_bajo_fp": 14.5,
                "penalizacion_estimada_ars": 45200.50,
                "moneda": "ARS",
                "timestamp_calculo": "2026-10-10T12:00:00Z",
            },
        )

    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://datamaq.local",
    )
    set_client(mock_client)

    penalizaciones = await datamaq_consultar_penalizaciones(planta_id="planta-pacheco", periodo_dias=7)

    assert penalizaciones["planta_id"] == "planta-pacheco"
    assert penalizaciones["penalizacion_estimada_ars"] == 45200.50
    assert penalizaciones["horas_bajo_fp"] == 14.5


@pytest.mark.asyncio
async def test_datamaq_consultar_penalizaciones_periodo_personalizado():
    """Prueba que el parámetro periodo_dias sea enviado correctamente a la API."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/analitica/penalizaciones/planta"
        assert request.url.params.get("planta_id") == "planta-pacheco"
        assert request.url.params.get("periodo_dias") == "14"
        return httpx.Response(
            200,
            json={"planta_id": "planta-pacheco", "periodo_dias": 14, "disponible": True},
        )

    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://datamaq.local",
    )
    set_client(mock_client)

    res = await datamaq_consultar_penalizaciones(planta_id="planta-pacheco", periodo_dias=14)
    assert res["periodo_dias"] == 14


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


def _handler_potencia(
    lecturas_por_id: dict[str, Any],
    errores: set[str] | None = None,
    alertas: list[dict[str, Any]] | None = None,
):
    """Mock de la API: dispositivos, alertas abiertas de la planta y serie instantánea por dispositivo."""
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


def _lectura(registrado_en: str, p_w: float, q_var: float, fp: float) -> dict[str, Any]:
    return {
        "registrado_en": registrado_en,
        "potencia_activa_total_W": p_w,
        "potencia_reactiva_total_VAR": q_var,
        "factor_potencia_total": fp,
    }


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_suma_dispositivos_por_bucket():
    """La planta suma P y Q de sus dispositivos por bucket de 5 min, no promedia dispositivos sueltos."""
    lecturas = {
        "d1": [
            _lectura("2026-10-10T12:00:00Z", 100_000.0, 50_000.0, 0.89),
            _lectura("2026-10-10T12:05:00Z", 120_000.0, 60_000.0, 0.93),
        ],
        "d2": [_lectura("2026-10-10T12:00:30Z", 50_000.0, 30_000.0, 0.91)],
    }
    set_client(
        httpx.AsyncClient(transport=httpx.MockTransport(_handler_potencia(lecturas)), base_url="http://datamaq.local")
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    # Bucket 12:00 = 150 kW / 80 kvar (d1+d2); bucket 12:05 = 120 kW / 60 kvar (solo d1)
    assert resumen["dispositivos_consultados"] == 2
    assert resumen["dispositivos_con_error"] == []
    assert resumen["puntos_medicion_count"] == 2
    assert resumen["potencia_activa_promedio_kw"] == 135.0
    assert resumen["potencia_activa_max_kw"] == 150.0
    assert resumen["potencia_reactiva_promedio_kvar"] == 70.0
    assert resumen["potencia_reactiva_max_kvar"] == 80.0
    # Vectorial global: S = sqrt(270^2 + 140^2) ≈ 304.14 -> 270 / 304.14 ≈ 0.888
    assert resumen["factor_potencia_promedio"] == pytest.approx(0.888, abs=1e-3)
    assert resumen["cobertura_puntos_pct"] == 0.7
    assert resumen["advertencia_datos"] == "Datos incompletos (<80% de cobertura)"


@pytest.mark.asyncio
async def test_potencia_reciente_advierte_medidor_en_signo_invertido():
    """#31 criterio 1: un medidor con alerta POTENCIA_NEGATIVA abierta aparece en advertencias_calidad.
    El 369 de Los Constituyentes tuvo P negativa del 6 al 13 de octubre; la respuesta no debe entregar solo el número."""
    lecturas = {
        "m369": [_lectura("2026-10-10T12:00:00Z", -33_000.0, 0.0, 0.0)],
        "m1": [_lectura("2026-10-10T12:00:00Z", 50_000.0, 20_000.0, 0.93)],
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
            transport=httpx.MockTransport(_handler_potencia(lecturas, alertas=alertas)), base_url="http://datamaq.local"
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
        httpx.AsyncClient(transport=httpx.MockTransport(_handler_potencia(lecturas)), base_url="http://datamaq.local")
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    (medidor,) = resumen["medidores"]
    assert medidor["dispositivo_id"] == "m369"
    assert medidor["fases_medidas"] == ["R", "S"]
    assert medidor["fases_faltantes"] == ["T"]
    assert medidor["cobertura_fase_pct"] == {"R": 100.0, "S": 100.0, "T": 0.0}
    assert resumen["advertencias_calidad"] == []


def _rafaga(desde_seg: int, n: int, p_w: float, q_var: float) -> list[dict[str, Any]]:
    """Lecturas crudas del buffer en vivo (modo tiempo real: una cada ~7 s) dentro del bucket de las 12:05."""
    return [_lectura(f"2026-10-10T12:05:{(desde_seg + 7 * i) % 60:02d}Z", p_w, q_var, 0.95) for i in range(n)]


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_no_suma_las_lecturas_del_mismo_medidor_en_un_bucket():
    """#18: /instantaneous antepone las lecturas crudas del buffer en vivo, que caen todas en el último bucket.
    Sumarlas multiplicaba la potencia por la cantidad de lecturas: 40 x 570,28 kW = 22 811 kW, el "pico" de Durax."""
    lecturas = {
        "d1": [_lectura("2026-10-10T12:00:00Z", 570_280.0, 180_000.0, 0.95), *_rafaga(0, 40, 570_280.0, 180_000.0)]
    }
    set_client(
        httpx.AsyncClient(transport=httpx.MockTransport(_handler_potencia(lecturas)), base_url="http://datamaq.local")
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["potencia_activa_max_kw"] == 570.28
    assert resumen["potencia_activa_promedio_kw"] == 570.28
    assert resumen["potencia_reactiva_max_kvar"] == 180.0


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_promedia_por_medidor_y_suma_entre_medidores():
    """Dos medidores con distinta cantidad de lecturas en el bucket: el promedio va por medidor, la suma entre ellos.
    d1: 40 lecturas (100 y 200 kW alternadas, promedio 150) + d2: 1 lectura de 50 kW → 200 kW, no 6 050 kW."""
    d1 = [_lectura(f"2026-10-10T12:05:{i % 60:02d}Z", 100_000.0 if i % 2 else 200_000.0, 0.0, 1.0) for i in range(40)]
    lecturas = {"d1": d1, "d2": [_lectura("2026-10-10T12:05:30Z", 50_000.0, 0.0, 1.0)]}
    set_client(
        httpx.AsyncClient(transport=httpx.MockTransport(_handler_potencia(lecturas)), base_url="http://datamaq.local")
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["puntos_medicion_count"] == 1
    assert resumen["potencia_activa_max_kw"] == 200.0


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_fp_del_bucket_no_se_distorsiona_por_la_cantidad_de_lecturas():
    """Q se sumaba igual que P: con 40 lecturas de un medidor que solo tiene P y 1 de otro que solo tiene Q, el FP
    vectorial daba ~1,0 (20 000 kW contra 500 kvar). Promediando por medidor: 500 kW y 500 kvar → 0,707."""
    lecturas = {
        "m1": _rafaga(0, 40, 500_000.0, 0.0),
        "m2": [_lectura("2026-10-10T12:05:30Z", 0.0, 500_000.0, 0.0)],
    }
    set_client(
        httpx.AsyncClient(transport=httpx.MockTransport(_handler_potencia(lecturas)), base_url="http://datamaq.local")
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["potencia_reactiva_max_kvar"] == 500.0
    assert resumen["factor_potencia_promedio"] == pytest.approx(0.707, abs=1e-3)


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_calculo_vectorial_fp():
    """Un bucket con Medidor 1 (P=100kW, Q=0kvar, FP=1.0) y Medidor 2 (P=0kW, Q=100kvar, FP=0.0).

    Promedio lineal erróneo anterior: 0.50.
    Cálculo vectorial regulatorio esperado: 100 / sqrt(100^2 + 100^2) = 100 / 141.42 ≈ 0.707.
    """
    lecturas = {
        "m1": [_lectura("2026-10-10T12:00:00Z", 100_000.0, 0.0, 1.0)],
        "m2": [_lectura("2026-10-10T12:00:00Z", 0.0, 100_000.0, 0.0)],
    }
    set_client(
        httpx.AsyncClient(transport=httpx.MockTransport(_handler_potencia(lecturas)), base_url="http://datamaq.local")
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["factor_potencia_promedio"] == pytest.approx(0.707, abs=1e-3)


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_cobertura_adecuada_sin_advertencia():
    """Con cobertura >= 80%, no debe incluir advertencia_datos."""
    # Para 1 hora: esperados = 12 puntos. Creamos 10 puntos (10/12 = 83.3%)
    lecturas_d1 = [_lectura(f"2026-10-10T12:{i * 5:02d}:00Z", 50_000.0, 20_000.0, 0.93) for i in range(10)]
    set_client(
        httpx.AsyncClient(
            transport=httpx.MockTransport(_handler_potencia({"d1": lecturas_d1})), base_url="http://datamaq.local"
        )
    )
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=1)
    assert resumen["cobertura_puntos_pct"] == 83.3
    assert "advertencia_datos" not in resumen


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_dispositivo_con_error_no_corta():
    """Un dispositivo que responde 404 se reporta y no tumba la consulta de la planta."""
    lecturas = {"d1": [_lectura("2026-10-10T12:00:00Z", 80_000.0, 40_000.0, 0.9)], "d2": []}
    handler = _handler_potencia(lecturas, errores={"d2"})
    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["dispositivos_con_error"] == ["d2"]
    assert resumen["potencia_activa_promedio_kw"] == 80.0


@pytest.mark.asyncio
async def test_datamaq_consultar_potencia_reciente_planta_sin_dispositivos():
    set_client(httpx.AsyncClient(transport=httpx.MockTransport(_handler_potencia({})), base_url="http://datamaq.local"))
    resumen = await datamaq_consultar_potencia_reciente(planta_id="planta-pacheco", horas=24)
    assert resumen["dispositivos_consultados"] == 0
    assert resumen["puntos_medicion_count"] == 0
    assert resumen["potencia_activa_promedio_kw"] is None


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
        await datamaq_analizar_capacitores(planta_id="planta-fantasma")

    assert "404" in str(exc_info.value)
    assert "Planta inexistente" in str(exc_info.value)


@pytest.mark.asyncio
async def test_propagacion_token_desde_context_header():
    """Valida que el header Authorization recibido en FastMCP Context se propague como Bearer token."""
    header_recibido: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        header_recibido.append(request.headers.get("authorization"))
        return httpx.Response(200, json=[{"planta_id": "planta-test"}])

    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://datamaq.local",
    )
    set_client(mock_client)

    mock_ctx = MagicMock(spec=Context)
    mock_request = MagicMock()
    mock_request.headers = {"authorization": "Bearer oauth-dynamic-token-xyz"}
    mock_ctx.request_context.request = mock_request

    resultado = await datamaq_listar_plantas(ctx=mock_ctx)

    assert len(resultado) == 1
    assert header_recibido == ["Bearer oauth-dynamic-token-xyz"]


@pytest.mark.asyncio
async def test_propagacion_token_desde_variable_entorno(monkeypatch: pytest.MonkeyPatch):
    """Valida que si no hay Context, se use DATAMAQ_AUTH_TOKEN de entorno."""
    monkeypatch.setenv("DATAMAQ_AUTH_TOKEN", "token-desde-env-123")
    header_recibido: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        header_recibido.append(request.headers.get("authorization"))
        return httpx.Response(200, json=[{"planta_id": "planta-test"}])

    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://datamaq.local",
    )
    set_client(mock_client)

    resultado = await datamaq_listar_plantas(ctx=None)

    assert len(resultado) == 1
    assert header_recibido == ["Bearer token-desde-env-123"]


@pytest.mark.asyncio
async def test_prioridad_header_sobre_variable_entorno(monkeypatch: pytest.MonkeyPatch):
    """Valida que el header en Context tenga precedencia sobre DATAMAQ_AUTH_TOKEN."""
    monkeypatch.setenv("DATAMAQ_AUTH_TOKEN", "token-env-ignorado")
    header_recibido: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        header_recibido.append(request.headers.get("authorization"))
        return httpx.Response(200, json=[{"planta_id": "planta-test"}])

    mock_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://datamaq.local",
    )
    set_client(mock_client)

    mock_ctx = MagicMock(spec=Context)
    mock_request = MagicMock()
    mock_request.headers = {"authorization": "Bearer token-header-prioritario"}
    mock_ctx.request_context.request = mock_request

    resultado = await datamaq_listar_plantas(ctx=mock_ctx)

    assert len(resultado) == 1
    assert header_recibido == ["Bearer token-header-prioritario"]


@pytest.mark.asyncio
async def test_error_sin_token_cuando_no_hay_cliente_mock(monkeypatch: pytest.MonkeyPatch):
    """Valida que se emita error 401 si no hay token (ni header ni env) y no hay cliente mock."""
    monkeypatch.delenv("DATAMAQ_AUTH_TOKEN", raising=False)
    set_client(None)

    with pytest.raises(RuntimeError) as exc_info:
        await datamaq_listar_plantas(ctx=None)

    assert "Error 401 (No autorizado)" in str(exc_info.value)
    assert "DATAMAQ_AUTH_TOKEN" in str(exc_info.value)


def test_archivo_claude_desktop_config_valido():
    """Valida la integridad del archivo de configuración claude_desktop_config.json."""
    config_path = Path(__file__).parent / "claude_desktop_config.json"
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
    """Verifica que el servidor arranque en modo stdio y responda a 'initialize' de MCP."""
    proc = subprocess.Popen(
        [sys.executable, "-m", "tools.mcp.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "DATAMAQ_API_URL": "http://localhost:8000"},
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
        return httpx.Response(200, json=[{"id": "d1", "nombre": "M1", "planta": planta}])
    if ruta == "/api/v1/alertas":
        return httpx.Response(200, json=[{"dispositivo_id": "d1", "tipo": "bajo_fp", "planta": planta}])
    if ruta.startswith("/api/v1/telemetria/"):
        return httpx.Response(200, json=[])
    return httpx.Response(200, json={"planta": planta, "direccion": "Av. Siempre Viva 742", "valor": 1.0})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "herramienta,argumentos",
    [
        (datamaq_listar_plantas, {}),
        (datamaq_consultar_alertas, {"planta_id": "planta-alpha"}),
        (datamaq_analizar_capacitores, {"planta_id": "planta-alpha"}),
        (datamaq_consultar_penalizaciones, {"planta_id": "planta-alpha"}),
        (datamaq_consultar_potencia_reciente, {"planta_id": "planta-alpha"}),
        (datamaq_optimizar_capacidad_convenida, {"planta_id": "planta-alpha"}),
        (datamaq_consultar_facturas_distribuidora, {"planta_id": "planta-alpha"}),
        (datamaq_consultar_calidad_enre628, {"planta_id": "planta-alpha"}),
        (datamaq_diagnosticar_anomalias_electricas, {"dispositivo_id": "d1"}),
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
        assert f'"{clave}"' not in serializado, f"{herramienta.__name__} expone {clave}"


@pytest.mark.asyncio
async def test_listar_plantas_solo_devuelve_los_campos_de_identificacion():
    """Allowlist de #37: la planta conserva identidad y fechas, y nada más."""
    set_client(
        httpx.AsyncClient(transport=httpx.MockTransport(_handler_con_ubicacion), base_url="http://datamaq.local")
    )

    plantas = await datamaq_listar_plantas()

    assert set(plantas[0]) == {"id", "organizacion_id", "nombre", "slug", "creado_en", "actualizado_en"}


# ==============================================================================
# Pruebas de la Fase 1: Catálogo de Auditoría Tarifaria y Calidad (Issue #187)
# ==============================================================================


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

    # Sin año: retorna ambas
    todas = await datamaq_consultar_facturas_distribuidora("durax")
    assert len(todas) == 2
    assert todas[0]["periodo"] == "2026-09"
    assert todas[0]["total_facturado_ars"] == 5000000.00

    # Con filtro 2026: retorna solo la primera
    solo_2026 = await datamaq_consultar_facturas_distribuidora("durax", anio=2026)
    assert len(solo_2026) == 1
    assert solo_2026[0]["periodo"] == "2026-09"

    # Con filtro 2024: vacío
    solo_2024 = await datamaq_consultar_facturas_distribuidora("durax", anio=2024)
    assert len(solo_2024) == 0


def test_datamaq_auditar_balance_factura_cuadratura():
    """Prueba la validación determinista de balance contable con tolerancia de $1.00 ARS."""
    # 1. Cuadratura exacta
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

    # 2. Tolerancia de redondeo (diferencia de $0.50 ARS)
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

    # 3. Desbalance contable (diferencia de $200.00 ARS)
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
async def test_datamaq_consultar_calidad_enre628_semaforo():
    """Prueba la evaluación de calidad del factor de potencia bajo Res. ENRE 628/2024."""

    def handler_verde(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/penalizaciones/planta":
            return httpx.Response(200, json={"penalizacion_estimada_ars": 0.0, "horas_bajo_fp": 0.0})
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[{"id": "m1", "ubicacion_tag": "TGBT"}])
        if request.url.path.startswith("/api/v1/telemetria/"):
            return httpx.Response(
                200,
                json=[
                    {
                        "fase_r": {"net_active_power_W": 10000.0, "reactive_power_var": 2000.0},
                        "fase_s": {"net_active_power_W": 10000.0, "reactive_power_var": 2000.0},
                        "fase_t": {"net_active_power_W": 10000.0, "reactive_power_var": 2000.0},
                        "power_factor": 0.98,
                    }
                ],
            )
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler_verde), base_url="http://datamaq.local"))
    res_verde = await datamaq_consultar_calidad_enre628("durax")
    assert res_verde["zona_semaforo"] == "Verde"
    assert res_verde["recargo_proyectado_ars"] == 0.0
    assert "ENRE 628/2024" in res_verde["normativa"]

    # Simular semáforo Rojo (< 0.85)
    def handler_rojo(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/analitica/penalizaciones/planta":
            return httpx.Response(200, json={"penalizacion_estimada_ars": 350000.0, "horas_bajo_fp": 120.0})
        if request.url.path == "/api/v1/dispositivos":
            return httpx.Response(200, json=[{"id": "m1", "ubicacion_tag": "TGBT"}])
        if request.url.path.startswith("/api/v1/telemetria/"):
            return httpx.Response(
                200,
                json=[
                    {
                        "fase_r": {"net_active_power_W": 10000.0, "reactive_power_var": 9000.0},
                        "fase_s": {"net_active_power_W": 10000.0, "reactive_power_var": 9000.0},
                        "fase_t": {"net_active_power_W": 10000.0, "reactive_power_var": 9000.0},
                        "power_factor": 0.74,
                    }
                ],
            )
        if request.url.path == "/api/v1/alertas":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler_rojo), base_url="http://datamaq.local"))
    res_rojo = await datamaq_consultar_calidad_enre628("durax")
    assert res_rojo["zona_semaforo"] == "Rojo"
    assert res_rojo["recargo_proyectado_ars"] == 350000.0
    assert "urgente" in res_rojo["acciones_recomendadas"].lower()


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
                        "voltage_a": 250.0,  # Sobretensión (> 242V)
                        "voltage_b": 210.0,
                        "voltage_c": 180.0,  # Subtensión (< 198V)
                        "current_a": 120.0,
                        "current_b": 50.0,
                        "current_c": 40.0,  # Desbalance de corriente pronunciado
                        "desbalance_tension": 18.0,  # > 15%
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


@pytest.mark.asyncio
async def test_aislamiento_multitenant_rechaza_planta_ajena():
    def handler(request: httpx.Request) -> httpx.Response:
        # La API de DataMaq valida planta_ownership y retorna 403 ante una planta ajena
        if request.url.params.get("planta_id") == "planta-ajena-no-autorizada":
            return httpx.Response(
                403,
                json={"detail": "acceso_denegado_planta: la planta no pertenece a la organización del usuario"},
            )
        return httpx.Response(200, json=[])

    set_client(httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://datamaq.local"))

    with pytest.raises(RuntimeError) as exc_info:
        await datamaq_consultar_alertas(planta_id="planta-ajena-no-autorizada")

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
