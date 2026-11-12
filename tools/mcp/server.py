"""tools/mcp/server.py — Servidor MCP (Model Context Protocol) para DataMaq.

Expone herramientas de diagnóstico y analítica energética para Claude Desktop y Claude Code
utilizando FastMCP sobre transporte stdio y cliente HTTP httpx.
"""

import math
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from typing import Any

import httpx
from mcp.server.fastmcp import Context, FastMCP

mcp = FastMCP(
    "datamaq-mcp",
    instructions=(
        "Servidor MCP de telemetría y diagnóstico energético industrial de DataMaq. "
        "Permite consultar plantas, alertas, analítica de compensación reactiva "
        "(banco de capacitores), penalizaciones por bajo cos phi, curvas de potencia, "
        "optimización de capacidad convenida (Res. ENRE 303/2025), histórico de facturas "
        "de distribuidora, auditoría de balance contable y diagnóstico de anomalías eléctricas."
    ),
)
mcp.settings.transport_security = None
mcp.settings.streamable_http_path = "/"

_custom_client: httpx.AsyncClient | None = None


def set_client(client: httpx.AsyncClient | None) -> None:
    """Inyecta un cliente httpx personalizado (utilizado en pruebas con MockTransport)."""
    global _custom_client
    _custom_client = client


def _obtener_configuracion() -> tuple[str, str | None]:
    """Obtiene la URL base y el token JWT de las variables de entorno."""
    es_produccion = (
        os.getenv("APP_ENV") == "production"
        or os.getenv("ENVIRONMENT") == "production"
        or os.path.exists("/var/www/datamaq-telemetry")
    )
    default_url = "http://127.0.0.1:8885" if es_produccion else "http://localhost:8000"
    api_url = os.getenv("DATAMAQ_API_URL", default_url).rstrip("/")
    auth_token = os.getenv("DATAMAQ_AUTH_TOKEN")
    return api_url, auth_token


def _resolver_token(ctx: Context | None = None) -> str | None:
    """Resuelve el token Bearer en orden de prioridad:
    1. Header Authorization entrante vía MCP Context (clientes HTTP / OAuth como Claude.ai).
    2. Variable de entorno DATAMAQ_AUTH_TOKEN (modo CLI stdio).
    3. Si no existe ninguno y no hay _custom_client inyectado para tests, emite excepción 401.
    """
    if ctx is not None:
        try:
            req_ctx = getattr(ctx, "request_context", None)
            if req_ctx is not None:
                request = getattr(req_ctx, "request", None)
                if request is not None and hasattr(request, "headers") and request.headers is not None:
                    auth_header = request.headers.get("authorization")
                    if auth_header:
                        if auth_header.lower().startswith("bearer "):
                            return auth_header[7:].strip()
                        return auth_header.strip()
        except Exception:
            pass

    token_env = os.getenv("DATAMAQ_AUTH_TOKEN")
    if token_env and token_env.strip():
        return token_env.strip()

    if _custom_client is not None:
        return None

    raise RuntimeError(
        "Error 401 (No autorizado): No se suministró token de autenticación (vía header Bearer o DATAMAQ_AUTH_TOKEN)."
    )


@asynccontextmanager
async def _obtener_cliente_http() -> AsyncIterator[httpx.AsyncClient]:
    """Context manager que provee un AsyncClient para interactuar con DataMaq API."""
    if _custom_client is not None:
        yield _custom_client
        return

    api_url, _ = _obtener_configuracion()
    headers: dict[str, str] = {
        "Accept": "application/json",
        "User-Agent": "DataMaq-MCP-Server/1.0",
    }
    async with httpx.AsyncClient(base_url=api_url, headers=headers, timeout=30.0) as client:
        yield client


_LIMITE_PETICIONES_PAT_POR_MINUTO = 60
_VENTANA_RATE_LIMIT_PAT_SEGUNDOS = 60.0
_historial_peticiones_pat: dict[str, list[float]] = {}


def _verificar_rate_limit_pat(token: str | None) -> None:
    """Aplica rate limit defensivo en memoria (60 req/min) por token PAT (dmk_live_...)."""
    if not token or not token.startswith("dmk_live_"):
        return

    clave = token[:16]
    ahora = time.monotonic()
    ventana_inicio = ahora - _VENTANA_RATE_LIMIT_PAT_SEGUNDOS

    historial = _historial_peticiones_pat.get(clave, [])
    historial = [t for t in historial if t > ventana_inicio]

    if len(historial) >= _LIMITE_PETICIONES_PAT_POR_MINUTO:
        _historial_peticiones_pat[clave] = historial
        raise RuntimeError(
            f"Error 429 (Límite excedido): Se ha superado el límite defensivo de {_LIMITE_PETICIONES_PAT_POR_MINUTO} "
            "solicitudes por minuto para este token PAT."
        )

    historial.append(ahora)
    _historial_peticiones_pat[clave] = historial


def _limpiar_rate_limit_pat() -> None:
    """Limpia el registro de rate limit de tokens PAT (uso exclusivo en tests)."""
    _historial_peticiones_pat.clear()


async def _ejecutar_peticion(
    metodo: str,
    ruta: str,
    token: str | None = None,
    _skip_rate_limit: bool = False,
    **kwargs: Any,
) -> Any:
    """Ejecuta una petición HTTP contra la API de DataMaq gestionando errores."""
    if not _skip_rate_limit:
        _verificar_rate_limit_pat(token)

    headers = dict(kwargs.pop("headers", {}) or {})
    if token:
        headers["Authorization"] = f"Bearer {token}"

    async with _obtener_cliente_http() as client:
        try:
            response = await client.request(metodo, ruta, headers=headers, **kwargs)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            codigo = exc.response.status_code
            try:
                detalle = exc.response.json().get("detail", exc.response.text)
            except Exception:
                detalle = exc.response.text

            if codigo == 401:
                mensaje = (
                    "Error 401 (No autorizado): Verifique que DATAMAQ_AUTH_TOKEN "
                    f"sea válido y esté configurado. Detalle: {detalle}"
                )
            elif codigo == 403:
                mensaje = (
                    f"Error 403 (Acceso denegado): No posee permisos suficientes para acceder a la planta o recurso en {ruta}. "
                    f"Detalle: {detalle}"
                )
            elif codigo == 404:
                mensaje = f"Error 404 (No encontrado): El recurso solicitado en {ruta} no existe. Detalle: {detalle}"
            else:
                mensaje = f"Error HTTP {codigo} al consultar {ruta}: {detalle}"

            raise RuntimeError(mensaje) from exc
        except httpx.RequestError as exc:
            raise RuntimeError(f"Error de conexión con DataMaq API ({ruta}): {exc}") from exc


# Dirección y coordenadas de la planta no se exponen al MCP (decisión 2026-10-15, issue #37).
# La API las devuelve porque la app las usa: el filtro vive acá, no en el endpoint.
_CLAVES_UBICACION = frozenset({"direccion", "latitud", "longitud"})
_CAMPOS_PLANTA_PERMITIDOS = frozenset({"id", "organizacion_id", "nombre", "slug", "creado_en", "actualizado_en"})


def _sin_ubicacion(valor: Any) -> Any:
    """Quita `direccion`, `latitud` y `longitud` de cualquier nivel de una respuesta de la API."""
    if isinstance(valor, dict):
        return {k: _sin_ubicacion(v) for k, v in valor.items() if k not in _CLAVES_UBICACION}
    if isinstance(valor, list):
        return [_sin_ubicacion(v) for v in valor]
    return valor


@mcp.tool()
async def datamaq_listar_plantas(ctx: Context | None = None) -> list[dict[str, Any]]:
    """Retorna las plantas industriales a las que el usuario autenticado tiene acceso en DataMaq.

    Las plantas agrupan uno o más medidores de energía eléctrica (tableros generales,
    trafos o celdas de media tensión). Toda la analítica y diagnósticos posteriores se
    agregan a nivel planta sumando vectorialmente las mediciones de sus dispositivos.
    """
    token = _resolver_token(ctx)
    resultado = await _ejecutar_peticion("GET", "/api/v1/plantas", token=token)
    plantas = resultado if isinstance(resultado, list) else [resultado]
    return [{k: v for k, v in p.items() if k in _CAMPOS_PLANTA_PERMITIDOS} for p in plantas if isinstance(p, dict)]


@mcp.tool()
async def datamaq_consultar_alertas(
    planta_id: str,
    solo_abiertas: bool = True,
    ctx: Context | None = None,
) -> list[dict[str, Any]]:
    """Lista las alertas eléctricas y operativas aisladas para la planta especificada.

    Aisla y enriquece las alertas correspondientes a los medidores de la planta con
    `planta_id` y `dispositivo_tag`. Discrimina alertas por bajo factor de potencia según
    los criterios normativos:
    - Umbral tarifario clásico de distribuidoras (FP < 0.85): penalizaciones severas y recargos.
    - Umbral normativo regulatorio vigente ENRE 85/2024 (FP < 0.95): requerimiento federal
      de eficiencia y base de dimensionamiento de bancos de capacitores.

    Args:
        planta_id: Identificador de la planta industrial.
        solo_abiertas: Si es True, solo retorna alertas no resueltas.
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.
    """
    token = _resolver_token(ctx)
    dispositivos_resp = await _ejecutar_peticion(
        "GET", "/api/v1/dispositivos", token=token, params={"planta_id": planta_id}
    )
    dispositivos_map: dict[str, str] = {}
    if isinstance(dispositivos_resp, list):
        for d in dispositivos_resp:
            if isinstance(d, dict) and d.get("id"):
                dispositivos_map[d["id"]] = d.get("ubicacion_tag") or d.get("nombre") or d["id"]

    parametros: dict[str, Any] = {
        "planta_id": planta_id,
        "solo_abiertas": solo_abiertas,
    }
    resultado = await _ejecutar_peticion("GET", "/api/v1/alertas", token=token, params=parametros)
    alertas_raw = resultado if isinstance(resultado, list) else [resultado]

    alertas_filtradas: list[dict[str, Any]] = []
    for a in alertas_raw:
        if not isinstance(a, dict):
            continue
        dev_id = a.get("dispositivo_id")
        if dev_id and dev_id in dispositivos_map:
            alerta_enriquecida = dict(a)
            alerta_enriquecida["planta_id"] = planta_id
            alerta_enriquecida["dispositivo_tag"] = dispositivos_map[dev_id]
            alertas_filtradas.append(alerta_enriquecida)

    return _sin_ubicacion(alertas_filtradas)


@mcp.tool()
async def datamaq_analizar_capacitores(
    planta_id: str,
    periodo_dias: int = 30,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Ejecuta la analítica SSOT de banco de capacitores y recomendación de compensación en kVAr.

    Calcula la potencia reactiva necesaria para alcanzar el factor de potencia objetivo normativo
    ENRE 85/2024 (FP >= 0.95, típicamente objetivo 0.96) a partir de la integración vectorial
    de potencia activa (kW) y reactiva (kVAr) de todos los medidores de la planta en la ventana.
    Distingue la compensación regulatoria (meta 0.95) del límite de recargos tarifarios (0.85).

    Args:
        planta_id: Identificador único de la planta industrial.
        periodo_dias: Ventana de análisis en días (por defecto 30, mínimo según ISO 50001).
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.
    """
    token = _resolver_token(ctx)
    parametros: dict[str, Any] = {
        "planta_id": planta_id,
        "periodo_dias": periodo_dias,
    }
    resultado = await _ejecutar_peticion(
        "GET", "/api/v1/analitica/banco-capacitores/planta", token=token, params=parametros
    )
    # La recomendación de kVAr se calcula sobre el agregado de la planta: si un medidor tiene TI o signo abierto,
    # se declara junto al número para no recomendar compensación a partir de un dato malo (#31).
    recoleccion = await _recolectar_planta(planta_id, periodo_dias * 24, token)
    respuesta: dict[str, Any] = dict(resultado) if isinstance(resultado, dict) else {"resultado": resultado}
    respuesta["advertencias_calidad"] = recoleccion["advertencias_calidad"]
    respuesta["dispositivos_con_error"] = recoleccion["con_error"]
    respuesta["medidores"] = recoleccion["medidores"]
    return _sin_ubicacion(respuesta)


@mcp.tool()
async def datamaq_consultar_penalizaciones(
    planta_id: str,
    periodo_dias: int = 7,
    periodo_facturacion: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Obtiene el acumulado estimado de recargos y multas por bajo factor de potencia (cos phi).

    Evalúa los intervalos donde el factor de potencia global de la planta desciende por debajo
    del umbral tarifario contractual (0.85), a partir de mediciones reales agregadas a nivel planta.
    Permite parametrizar la ventana de análisis (`periodo_dias`, 1 a 30 días, por defecto 7).
    Distingue el umbral tarifario de penalización (0.85) del estándar normativo ENRE 85/2024 (0.95).

    Args:
        planta_id: Identificador único de la planta industrial.
        periodo_dias: Ventana de análisis en días (por defecto 7, de 1 a 30 días).
        periodo_facturacion: Período de facturación AAAA-MM. Si se indica, la cifra sale solo de la
            factura verificada de ese período, con distribuidora, tarifa y fuente. Sin factura
            verificada devuelve null con motivo.
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.
    """
    token = _resolver_token(ctx)
    parametros: dict[str, Any] = {
        "planta_id": planta_id,
        "periodo_dias": periodo_dias,
    }
    if periodo_facturacion is not None:
        parametros["periodo_facturacion"] = periodo_facturacion
    resultado = await _ejecutar_peticion(
        "GET", "/api/v1/analitica/penalizaciones/planta", token=token, params=parametros
    )
    if isinstance(resultado, dict):
        return _sin_ubicacion(resultado)
    return {"resultado": _sin_ubicacion(resultado)}


_BUCKET_SEGUNDOS = 300  # Serie de planta en buckets de 5 min (misma granularidad que el backend)


def _promedios_por_bucket(lecturas: list[dict[str, Any]]) -> dict[int, tuple[float | None, float | None]]:
    """P y Q promedio de UN dispositivo por bucket de 5 min."""
    acumulado: dict[int, tuple[list[float], list[float]]] = {}
    for lectura in lecturas:
        marca = lectura.get("registrado_en")
        if not isinstance(marca, str):
            continue
        instante = datetime.fromisoformat(marca.replace("Z", "+00:00"))
        ps, qs = acumulado.setdefault(int(instante.timestamp()) // _BUCKET_SEGUNDOS, ([], []))
        p_w = lectura.get("potencia_activa_total_W")
        q_var = lectura.get("potencia_reactiva_total_VAR")
        if p_w is not None:
            ps.append(float(p_w))
        if q_var is not None:
            qs.append(float(q_var))
    return {
        clave: (sum(ps) / len(ps) if ps else None, sum(qs) / len(qs) if qs else None)
        for clave, (ps, qs) in acumulado.items()
    }


def _agregar_serie_planta(lecturas_por_dispositivo: list[list[dict[str, Any]]]) -> list[dict[str, float | None]]:
    """Promedia P y Q de cada dispositivo por bucket de 5 min, los suma entre dispositivos y calcula FP vectorial.

    El promedio por dispositivo es necesario: /instantaneous antepone las lecturas crudas del buffer en vivo (una cada
    pocos segundos en modo tiempo real), que caen todas en el último bucket. Sumarlas tal cual multiplicaba la potencia
    por la cantidad de lecturas: el "pico" de 22 811 kW de Durax eran ~40 lecturas de ~570 kW (#18). Es el mismo
    criterio que AgregadorDispositivosService en el backend (40d9dda).
    """
    buckets: dict[int, dict[str, Any]] = {}
    for lecturas in lecturas_por_dispositivo:
        for clave, (p_w, q_var) in _promedios_por_bucket(lecturas).items():
            bucket = buckets.setdefault(clave, {"p_w": None, "q_var": None})
            if p_w is not None:
                bucket["p_w"] = (bucket["p_w"] or 0.0) + p_w
            if q_var is not None:
                bucket["q_var"] = (bucket["q_var"] or 0.0) + q_var

    resultado = []
    for _, b in sorted(buckets.items()):
        p_w = b["p_w"]
        q_var = b["q_var"]
        p_kw = p_w / 1000.0 if p_w is not None else None
        q_kvar = q_var / 1000.0 if q_var is not None else None

        fp_bucket = None
        if p_w is not None or q_var is not None:
            p_val = p_w or 0.0
            q_val = q_var or 0.0
            s_val = math.sqrt(p_val**2 + q_val**2)
            if s_val > 0:
                fp_bucket = abs(p_val) / s_val

        resultado.append(
            {
                "p_kw": p_kw,
                "q_kvar": q_kvar,
                "fp": fp_bucket,
            }
        )
    return resultado


def _promedio(valores: list[float]) -> float | None:
    return sum(valores) / len(valores) if valores else None


# Alertas que invalidan el número agregado: TI mal cableado o signo invertido (ver #31, caso del medidor 369).
TIPOS_ALERTA_CALIDAD_TI = frozenset({"TI_INVERTIDO", "TI_DESCONECTADO", "POTENCIA_NEGATIVA"})
_CAMPOS_FASE = {"R": "fase_r", "S": "fase_s", "T": "fase_t"}


def _advertencias_calidad(alertas: list[dict[str, Any]], dispositivos_map: dict[str, str]) -> list[dict[str, Any]]:
    """Alertas abiertas de TI o de signo de los medidores de la planta. Si hay alguna, el agregado no es confiable."""
    advertencias: list[dict[str, Any]] = []
    for alerta in alertas:
        dev_id = alerta.get("dispositivo_id")
        if alerta.get("tipo_alerta") in TIPOS_ALERTA_CALIDAD_TI and dev_id in dispositivos_map:
            advertencias.append(
                {
                    "dispositivo_id": dev_id,
                    "dispositivo_tag": dispositivos_map[dev_id],
                    "tipo_alerta": alerta["tipo_alerta"],
                    "mensaje": alerta.get("mensaje"),
                }
            )
    return advertencias


def _cobertura_fases(lecturas: list[dict[str, Any]]) -> dict[str, Any]:
    """Fases con potencia activa medida en las lecturas de UN medidor. Una fase sin dato no cuenta como cero."""
    total = len(lecturas)
    cobertura: dict[str, float] = {}
    for fase, campo in _CAMPOS_FASE.items():
        con_dato = sum(
            1
            for lectura in lecturas
            if isinstance(lectura.get(campo), dict) and lectura[campo].get("net_active_power_W") is not None
        )
        cobertura[fase] = round(100.0 * con_dato / total, 1) if total else 0.0
    return {
        "muestras": total,
        "cobertura_fase_pct": cobertura,
        "fases_medidas": [fase for fase, pct in cobertura.items() if pct > 0],
        "fases_faltantes": [fase for fase, pct in cobertura.items() if pct == 0],
    }


async def _recolectar_planta(planta_id: str, horas: int, token: str | None) -> dict[str, Any]:
    """Lecturas instantáneas de cada medidor de la planta en las últimas `horas`, con su cobertura por fase y las
    alertas abiertas de TI o de signo. Base común de las herramientas que agregan a nivel planta (#31)."""
    dispositivos = await _ejecutar_peticion("GET", "/api/v1/dispositivos", token=token, params={"planta_id": planta_id})
    ids = (
        [d["id"] for d in dispositivos if isinstance(d, dict) and d.get("id")] if isinstance(dispositivos, list) else []
    )
    dispositivos_map: dict[str, str] = {
        d["id"]: d.get("ubicacion_tag") or d.get("nombre") or d["id"]
        for d in (dispositivos if isinstance(dispositivos, list) else [])
        if isinstance(d, dict) and d.get("id")
    }

    lecturas_por_dispositivo: list[list[dict[str, Any]]] = []
    medidores: list[dict[str, Any]] = []
    con_error: list[str] = []
    for dispositivo_id in ids:
        try:
            lecturas = await _ejecutar_peticion(
                "GET",
                f"/api/v1/telemetria/instantaneous/{dispositivo_id}",
                token=token,
                params={"hours": horas, "granularity": "5m", "limit": 5000},
            )
        except RuntimeError:
            con_error.append(dispositivo_id)
            continue
        if isinstance(lecturas, list):
            lista = [x for x in lecturas if isinstance(x, dict)]
            lecturas_por_dispositivo.append(lista)
            medidores.append(
                {
                    "dispositivo_id": dispositivo_id,
                    "dispositivo_tag": dispositivos_map.get(dispositivo_id, dispositivo_id),
                    **_cobertura_fases(lista),
                }
            )

    alertas = await _ejecutar_peticion(
        "GET", "/api/v1/alertas", token=token, params={"planta_id": planta_id, "solo_abiertas": True}
    )
    return {
        "ids": ids,
        "con_error": con_error,
        "medidores": medidores,
        "lecturas_por_dispositivo": lecturas_por_dispositivo,
        "advertencias_calidad": _advertencias_calidad(alertas if isinstance(alertas, list) else [], dispositivos_map),
    }


@mcp.tool()
async def datamaq_consultar_potencia_reciente(
    planta_id: str,
    horas: int = 24,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Consulta el resumen de demanda activa (kW) y reactiva (kVAr) de una planta en una ventana reciente.

    Recorre los medidores de la planta agregando vectorialmente las potencias activa (P) y
    reactiva (Q) por bucket de 5 min (S = sqrt(P^2 + Q^2), FP = |P| / S). El factor de potencia
    promedio del período se calcula sobre las sumas acumuladas vectoriales conforme a la regulación
    ENRE/CAMMESA, evitando distorsiones aritméticas en plantas multi-medidor.
    Incluye porcentaje de cobertura de mediciones y advertencia si es menor al 80%.
    Permite evaluar el desempeño frente al umbral tarifario (0.85) y normativo ENRE 85/2024 (0.95).

    Args:
        planta_id: Identificador único de la planta industrial.
        horas: Cantidad de horas recientes a consultar (por defecto 24, máximo 720).
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.
    """
    token = _resolver_token(ctx)
    recoleccion = await _recolectar_planta(planta_id, horas, token)
    ids = recoleccion["ids"]
    con_error = recoleccion["con_error"]
    medidores = recoleccion["medidores"]
    advertencias_calidad = recoleccion["advertencias_calidad"]

    serie = _agregar_serie_planta(recoleccion["lecturas_por_dispositivo"])
    p_kw = [b["p_kw"] for b in serie if b["p_kw"] is not None]
    q_kvar = [b["q_kvar"] for b in serie if b["q_kvar"] is not None]

    p_acum = sum(p_kw) if p_kw else 0.0
    q_acum = sum(q_kvar) if q_kvar else 0.0
    denominador = math.sqrt(p_acum**2 + q_acum**2)
    fp_global = (abs(p_acum) / denominador) if denominador > 0 else None

    puntos_esperados = (horas * 3600) // 300
    puntos_count = len(serie)
    cobertura_puntos_pct = round((puntos_count / puntos_esperados) * 100, 1) if puntos_esperados > 0 else 0.0

    respuesta: dict[str, Any] = {
        "planta_id": planta_id,
        "horas": horas,
        "metodo": "promedio por dispositivo y suma entre dispositivos, por bucket de 5 min",
        "dispositivos_consultados": len(ids),
        "dispositivos_con_error": con_error,
        "advertencias_calidad": advertencias_calidad,
        "medidores": medidores,
        "puntos_medicion_count": puntos_count,
        "cobertura_puntos_pct": cobertura_puntos_pct,
        "potencia_activa_promedio_kw": round(_promedio(p_kw), 2) if p_kw else None,
        "potencia_activa_max_kw": round(max(p_kw), 2) if p_kw else None,
        "potencia_reactiva_promedio_kvar": round(_promedio(q_kvar), 2) if q_kvar else None,
        "potencia_reactiva_max_kvar": round(max(q_kvar), 2) if q_kvar else None,
        "factor_potencia_promedio": round(fp_global, 3) if fp_global is not None else None,
    }
    if cobertura_puntos_pct < 80.0:
        respuesta["advertencia_datos"] = "Datos incompletos (<80% de cobertura)"

    return respuesta


@mcp.tool()
async def datamaq_optimizar_capacidad_convenida(
    planta_id: str,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Invoca la optimización determinista de Capacidad de Suministro Convenida (CSC).

    Aplica el algoritmo de cuantil 1/3 (percentil 33.3) sobre potencias máximas adquiridas
    bajo el marco regulatorio de la Res. ENRE 303/2025 para minimizar el costo combinado
    de potencia convenida y recargos por exceso de capacidad.

    Args:
        planta_id: Identificador único de la planta industrial.
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.

    Returns:
        Capacidad sugerida en kW, ahorro proyectado en ARS, costo anual con y sin
        optimización, método y descargo legal normativo.
    """
    token = _resolver_token(ctx)
    resultado = await _ejecutar_peticion(
        "GET",
        f"/api/v1/analitica/optimizacion-csc/{planta_id}",
        token=token,
    )
    if isinstance(resultado, dict):
        return _sin_ubicacion(resultado)
    return {"resultado": _sin_ubicacion(resultado)}


@mcp.tool()
async def datamaq_consultar_facturas_distribuidora(
    planta_id: str,
    anio: int | None = None,
    ctx: Context | None = None,
) -> list[dict[str, Any]]:
    """Consulta el histórico oficial de facturas de la distribuidora para una planta.

    Recupera los comprobantes oficiales registrados en la tabla `facturas_distribuidora`
    de la base de datos (Edesur, Edenor, Edelap). Permite filtrar por año de facturación.

    Args:
        planta_id: Identificador único de la planta industrial.
        anio: Año calendario de cuatro dígitos para filtrar comprobantes (ej. 2026). Opcional.
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.

    Returns:
        Lista de facturas con período, distribuidora, total facturado en ARS,
        cargos de potencia y energía, recargos por exceso y penalizaciones reactivas.
    """
    token = _resolver_token(ctx)
    facturas_raw = await _ejecutar_peticion(
        "GET",
        f"/api/v1/sge/plantas/{planta_id}/facturas-distribuidora",
        token=token,
    )
    if not isinstance(facturas_raw, list):
        facturas_raw = [facturas_raw] if facturas_raw else []

    facturas_filtradas: list[dict[str, Any]] = []
    anio_str = str(anio) if anio is not None else None

    for f in facturas_raw:
        if not isinstance(f, dict):
            continue
        periodo = str(f.get("periodo") or "")
        if anio_str and not periodo.startswith(anio_str):
            continue

        item = {
            "id": f.get("id"),
            "planta_id": planta_id,
            "periodo": periodo,
            "distribuidora": f.get("proveedor") or f.get("distribuidora") or "s/d",
            "tarifa": f.get("tarifa"),
            "total_facturado_ars": f.get("importe_total_ars") or f.get("total_facturado_ars") or 0.0,
            "cargos_potencia_ars": f.get("importe_potencia_ars") or f.get("cargos_potencia_ars") or 0.0,
            "cargos_energia_ars": f.get("importe_energia_ars") or f.get("cargos_energia_ars") or 0.0,
            "recargo_exceso_ars": f.get("recargo_exceso_ars") or 0.0,
            "penalizacion_reactiva_ars": f.get("penalizacion_reactiva_ars") or 0.0,
            "otros_impuestos_ars": f.get("importe_impuestos_ars") or f.get("otros_cargos_impuestos_ars") or 0.0,
            "csc_kw": f.get("potencia_contratada_punta_kw") or f.get("csc_kw"),
            "adquirida_kw": f.get("potencia_adquirida_punta_kw") or f.get("adquirida_kw"),
        }
        facturas_filtradas.append(item)

    return _sin_ubicacion(facturas_filtradas)


@mcp.tool()
def datamaq_auditar_balance_factura(
    total_facturado_ars: float,
    cargo_potencia_ars: float,
    cargo_energia_ars: float,
    recargo_exceso_ars: float,
    penalizacion_reactiva_ars: float,
    otros_impuestos_ars: float,
) -> dict[str, Any]:
    """Audita de forma determinista el balance de componentes de una factura eléctrica.

    Verifica la igualdad contable entre el total facturado y la suma de sus componentes:
    `total_facturado == cargo_potencia + cargo_energia + recargo_exceso + penalizacion_reactiva + otros_impuestos`
    con una tolerancia estricta de |Δ| <= $1,00 ARS para absorber redondeos de centavos.

    Args:
        total_facturado_ars: Monto total final facturado en pesos argentinos (ARS).
        cargo_potencia_ars: Cargo fijo o por capacidad de potencia convenida/adquirida.
        cargo_energia_ars: Cargo variable por energía activa consumida.
        recargo_exceso_ars: Recargo tarifario por exceso de potencia contratada (ENRE 303).
        penalizacion_reactiva_ars: Penalización por bajo factor de potencia / reactiva (ENRE 628).
        otros_impuestos_ars: Impuestos (IVA, tasas municipales, fondos provinciales).

    Returns:
        Dict con estado de cuadratura (bool), discrepancia en ARS y detalle de componentes.
    """
    t = Decimal(str(total_facturado_ars))
    cp = Decimal(str(cargo_potencia_ars))
    ce = Decimal(str(cargo_energia_ars))
    re = Decimal(str(recargo_exceso_ars))
    pr = Decimal(str(penalizacion_reactiva_ars))
    oi = Decimal(str(otros_impuestos_ars))

    suma = cp + ce + re + pr + oi
    discrepancia = t - suma
    tolerancia = Decimal("1.00")
    esta_cuadrada = abs(discrepancia) <= tolerancia

    return {
        "cuadra": esta_cuadrada,
        "discrepancia_ars": float(discrepancia),
        "total_facturado_ars": float(t),
        "suma_componentes_ars": float(suma),
        "tolerancia_maxima_ars": 1.00,
        "detalle": {
            "cargo_potencia_ars": float(cp),
            "cargo_energia_ars": float(ce),
            "recargo_exceso_ars": float(re),
            "penalizacion_reactiva_ars": float(pr),
            "otros_impuestos_ars": float(oi),
        },
        "mensaje": (
            "La factura se encuentra balanceada contablemente dentro de la tolerancia de $1,00 ARS."
            if esta_cuadrada
            else f"Discrepancia contable de ${abs(discrepancia):.2f} ARS excede la tolerancia permitida ($1,00 ARS)."
        ),
    }


@mcp.tool()
async def datamaq_consultar_calidad_enre628(
    planta_id: str,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Evalúa la calidad del factor de potencia reciente bajo la Resolución ENRE 628/2024.

    Determina la zona del semáforo normativo para la planta industrial:
    - Verde: cos phi >= 0.95 (Cumplimiento normativo y libre de penalización).
    - Amarillo: 0.85 <= cos phi < 0.95 (Régimen de apercibimiento / zona preventiva).
    - Rojo: cos phi < 0.85 (Zona de penalización tarifaria contractual severa).

    Args:
        planta_id: Identificador único de la planta industrial.
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.

    Returns:
        Zona del semáforo, factor de potencia representativo, recargo proyectado en ARS
        y acciones técnicas recomendadas.
    """
    token = _resolver_token(ctx)
    penalizaciones_resp = await _ejecutar_peticion(
        "GET",
        "/api/v1/analitica/penalizaciones/planta",
        token=token,
        params={"planta_id": planta_id, "periodo_dias": 7},
    )
    potencia_resp = await datamaq_consultar_potencia_reciente(planta_id=planta_id, horas=24, ctx=ctx)

    fp_reciente: float | None = potencia_resp.get("factor_potencia_promedio")
    recargo_ars: float = 0.0

    if isinstance(penalizaciones_resp, dict):
        recargo_ars = penalizaciones_resp.get("penalizacion_estimada_ars") or 0.0

    if fp_reciente is not None:
        fp_eval = round(fp_reciente, 3)
    else:
        horas_bajo = penalizaciones_resp.get("horas_bajo_fp", 0.0) if isinstance(penalizaciones_resp, dict) else 0.0
        fp_eval = 0.80 if horas_bajo and horas_bajo > 0 else 0.96

    if fp_eval >= 0.95:
        zona = "Verde"
        estado = "Optimo"
        acciones = (
            "Factor de potencia en cumplimiento con Res. ENRE 628/2024 (cos phi >= 0.95). "
            "Mantener monitoreo preventivo."
        )
    elif fp_eval >= 0.85:
        zona = "Amarillo"
        estado = "Alerta Preventiva"
        acciones = (
            "cos phi en rango intermedio (0.85 a 0.94). Planificar compensación reactiva "
            "adicional para evitar recargos normativos futuros bajo ENRE 628/2024."
        )
    else:
        zona = "Rojo"
        estado = "Penalizacion Activa"
        acciones = (
            "cos phi inferior al umbral contractual de 0.85. Inspección urgente de banco "
            "automático de capacitores para cortar recargos inmediatos en factura."
        )

    return _sin_ubicacion(
        {
            "planta_id": planta_id,
            "normativa": "Res. ENRE 628/2024",
            "zona_semaforo": zona,
            "estado": estado,
            "fp_reciente": fp_eval,
            "recargo_proyectado_ars": recargo_ars,
            "horas_bajo_fp": penalizaciones_resp.get("horas_bajo_fp")
            if isinstance(penalizaciones_resp, dict)
            else None,
            "acciones_recomendadas": acciones,
        }
    )


@mcp.tool()
async def datamaq_diagnosticar_anomalias_electricas(
    dispositivo_id: str,
    horas: int = 24,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Evalúa desbalances de fase y anomalías de tensión y corriente en un medidor.

    Analiza las lecturas instantáneas y alertas del medidor en la ventana especificada,
    detectando desbalances de tensión y corriente superiores al umbral crítico del 15%,
    subtensiones, sobretensiones y alertas abiertas.

    Args:
        dispositivo_id: Identificador del medidor o equipo.
        horas: Ventana temporal de análisis en horas (por defecto 24, máx 720).
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.

    Returns:
        Diagnóstico de calidad eléctrica con porcentajes de desbalance, conteo de
        anomalías y alertas activas de tensión y corriente.
    """
    token = _resolver_token(ctx)
    lecturas = await _ejecutar_peticion(
        "GET",
        f"/api/v1/telemetria/instantaneous/{dispositivo_id}",
        token=token,
        params={"hours": min(max(horas, 1), 720), "granularity": "auto", "limit": 5000},
    )
    alertas_resp = await _ejecutar_peticion(
        "GET",
        f"/api/v1/telemetria/alerts/{dispositivo_id}",
        token=token,
        params={"solo_abiertas": True, "limit": 100},
    )

    alertas = alertas_resp if isinstance(alertas_resp, list) else []
    lista_lecturas = lecturas if isinstance(lecturas, list) else []

    desbalances_tension: list[float] = []
    desbalances_corriente: list[float] = []
    anomalias_sobretension = 0
    anomalias_subtension = 0

    for lectura in lista_lecturas:
        if not isinstance(lectura, dict):
            continue
        desb_v = lectura.get("desbalance_tension")
        if desb_v is not None:
            desbalances_tension.append(float(desb_v))
        else:
            vr = lectura.get("voltage_a") or lectura.get("voltage_linea_V")
            vs = lectura.get("voltage_b")
            vt = lectura.get("voltage_c")
            if vr is not None and vs is not None and vt is not None:
                v_avg = (float(vr) + float(vs) + float(vt)) / 3.0
                if v_avg > 0:
                    max_dev = max(abs(float(vr) - v_avg), abs(float(vs) - v_avg), abs(float(vt) - v_avg))
                    desbalances_tension.append((max_dev / v_avg) * 100.0)

        cr = lectura.get("current_a")
        cs = lectura.get("current_b")
        ct = lectura.get("current_c")
        if cr is not None and cs is not None and ct is not None:
            c_avg = (float(cr) + float(cs) + float(ct)) / 3.0
            if c_avg > 1.0:
                max_dev_c = max(abs(float(cr) - c_avg), abs(float(cs) - c_avg), abs(float(ct) - c_avg))
                desbalances_corriente.append((max_dev_c / c_avg) * 100.0)

        for v_val in (lectura.get("voltage_a"), lectura.get("voltage_b"), lectura.get("voltage_c")):
            if v_val is not None:
                val = float(v_val)
                if val > 242.0:
                    anomalias_sobretension += 1
                elif 0 < val < 198.0:
                    anomalias_subtension += 1

    max_desbalance_v = max(desbalances_tension) if desbalances_tension else 0.0
    prom_desbalance_v = (sum(desbalances_tension) / len(desbalances_tension)) if desbalances_tension else 0.0
    max_desbalance_c = max(desbalances_corriente) if desbalances_corriente else 0.0

    umbral_excedido = max_desbalance_v > 15.0 or max_desbalance_c > 15.0

    return _sin_ubicacion(
        {
            "dispositivo_id": dispositivo_id,
            "horas_analizadas": horas,
            "muestras_analizadas": len(lista_lecturas),
            "desbalance_tension_max_pct": round(max_desbalance_v, 2),
            "desbalance_tension_promedio_pct": round(prom_desbalance_v, 2),
            "desbalance_corriente_max_pct": round(max_desbalance_c, 2),
            "supera_umbral_critico_15_pct": umbral_excedido,
            "anomalias_sobretension_count": anomalias_sobretension,
            "anomalias_subtension_count": anomalias_subtension,
            "alertas_abiertas_count": len(alertas),
            "alertas_abiertas": [
                {
                    "tipo_alerta": a.get("tipo_alerta"),
                    "severidad": a.get("severidad"),
                    "mensaje": a.get("mensaje"),
                    "fecha_inicio": a.get("fecha_inicio"),
                }
                for a in alertas
                if isinstance(a, dict)
            ],
            "diagnostico": (
                "Calidad de suministro degradada: se detectaron desbalances superiores al 15% o tensiones fuera de norma."
                if (umbral_excedido or anomalias_sobretension > 0 or anomalias_subtension > 0)
                else "Parámetros eléctricos dentro de tolerancia operativa normal."
            ),
        }
    )


def main() -> None:
    """Punto de entrada principal para ejecutar el servidor MCP en modo stdio."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
