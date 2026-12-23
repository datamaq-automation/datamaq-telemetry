"""tools/mcp/server.py — Servidor MCP (Model Context Protocol) para DataMaq.

Expone herramientas de diagnóstico y analítica energética para Claude Desktop y Claude Code
utilizando FastMCP sobre transporte stdio y cliente HTTP httpx.
"""

import asyncio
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
        "Permite consultar plantas industriales y optimizar la capacidad de suministro convenida (CSC) "
        "en base al histórico oficial de facturación y el marco regulatorio de la Res. ENRE 303/2025."
    ),
)
mcp.settings.transport_security = None
mcp.settings.streamable_http_path = "/"

_custom_client: httpx.AsyncClient | None = None


def set_client(client: httpx.AsyncClient | None) -> None:
    """Inyecta un cliente httpx personalizado (utilizado en pruebas con MockTransport)."""
    global _custom_client
    _custom_client = client


def _url_instancia_que_atiende() -> str | None:
    """URL local de la API que tiene montado este MCP, o None si no se atiende un request HTTP (modo stdio).

    `scope["server"]` es el socket donde el servidor aceptó la conexión: no depende de headers que mande el cliente
    ni del entorno. Staging y producción comparten la VPS, y así cada `/mcp` llama a su propia instancia (#319).
    """
    contexto = mcp.get_context()
    try:
        request = contexto.request_context.request
    except ValueError:
        return None
    servidor = request.scope.get("server") if request is not None else None
    if not servidor or not servidor[1]:
        return None
    host, puerto = servidor
    return f"http://[{host}]:{puerto}" if ":" in host else f"http://{host}:{puerto}"


def _resolver_url_api() -> str:
    """URL base de la API: `DATAMAQ_API_URL` si está definida; si no, la instancia que atiende el request.

    Nunca supone un entorno: sin ninguna de las dos, falla.
    """
    url = (os.getenv("DATAMAQ_API_URL") or "").strip() or _url_instancia_que_atiende()
    if not url:
        raise RuntimeError(
            "No se pudo determinar la URL de la API de DataMaq. Definir DATAMAQ_API_URL "
            "(por ejemplo, http://localhost:8000 en desarrollo)."
        )
    return url.rstrip("/")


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
        except (AttributeError, TypeError, KeyError):
            # Contexto MCP sin request HTTP válido; continúa con fallback de entorno.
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

    api_url = _resolver_url_api()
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
async def datamaq_optimizar_capacidad_convenida(
    planta_id: str,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Evalúa el histórico oficial de facturación de la distribuidora para calcular la CSC óptima.

    Analiza las potencias máximas registradas y la facturación histórica de la distribuidora concesionaria
    (Edesur, Edelap, Edenor) para calcular la Capacidad de Suministro Convenida (potencia contratada en kW)
    óptima que minimiza el costo eléctrico esperado de la planta industrial.

    Marco Normativo y Algoritmo:
        Aplica la solución analítica determinista de cuantil 1/3 (percentil 33.3) conforme a la
        Resolución ENRE 303/2025 (relación de recargo por exceso de potencia k = 1.5), equilibrando
        el costo de la potencia reservada fija contra la penalización por excesos de demanda punta/fuera de punta.

    Parámetros:
        planta_id: Identificador lógico único de la planta industrial (obtenido previamente mediante `datamaq_listar_plantas`).
        ctx: Contexto de ejecución FastMCP inyectado automáticamente para extracción del token Bearer del cliente.

    Interpretación de la Respuesta:
        - `csc_actual_kw`: Capacidad contratada actual declarada en la acometida/factura.
        - `csc_recomendada_kw`: Capacidad óptima recomendada calculada (en kW).
        - `ahorro_anual_estimado_ars`: Ahorro proyectado anual en pesos argentinos ($ ARS). Si es 0.0 y meses_analizados == 0,
          se debe advertir al usuario que se requiere cargar al menos una factura oficial de distribuidora para liquidar el ahorro monetario.
        - `costo_anual_actual_ars`: Costo anual estimado bajo la contratación vigente.
        - `costo_anual_optimizado_ars`: Costo anual estimado bajo la capacidad recomendada.
        - `descargo_legal`: La recomendación técnica es informativa; cualquier modificación contractual ante la distribuidora
          debe gestionarse bajo los plazos y condiciones mínimas estipulados por el reglamento de suministro vigente.

    Returns:
        Diccionario con la capacidad sugerida en kW, ahorro proyectado en ARS, costos comparativos,
        meses analizados y descargo legal normativo.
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


async def _consultar_lecturas_dispositivo(
    dispositivo_id: str,
    horas: int,
    token: str | None,
) -> tuple[str, list[dict[str, Any]]]:
    lecturas = await _ejecutar_peticion(
        "GET",
        f"/api/v1/telemetria/instantaneous/{dispositivo_id}",
        token=token,
        params={"hours": horas, "granularity": "5m", "limit": 5000},
    )
    if isinstance(lecturas, list):
        lista = [x for x in lecturas if isinstance(x, dict)]
        return dispositivo_id, lista
    return dispositivo_id, []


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

    tareas = [_consultar_lecturas_dispositivo(dispositivo_id, horas, token) for dispositivo_id in ids]
    resultados = await asyncio.gather(*tareas, return_exceptions=True)

    lecturas_por_dispositivo: list[list[dict[str, Any]]] = []
    medidores: list[dict[str, Any]] = []
    con_error: list[str] = []

    for idx, res in enumerate(resultados):
        dispositivo_id = ids[idx]
        if isinstance(res, BaseException):
            con_error.append(dispositivo_id)
            continue
        dev_id, lista = res
        lecturas_por_dispositivo.append(lista)
        medidores.append(
            {
                "dispositivo_id": dev_id,
                "dispositivo_tag": dispositivos_map.get(dev_id, dev_id),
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


_BUCKET_SEGUNDOS = 300


def _promedios_por_bucket(lecturas: list[dict[str, Any]]) -> dict[int, tuple[float | None, float | None]]:
    """P y Q promedio de UN dispositivo por bucket de 5 min."""
    acumulado: dict[int, tuple[list[float], list[float]]] = {}
    for lectura in lecturas:
        marca = lectura.get("registrado_en")
        if not isinstance(marca, str):
            continue
        try:
            instante = datetime.fromisoformat(marca.replace("Z", "+00:00"))
            ps, qs = acumulado.setdefault(int(instante.timestamp()) // _BUCKET_SEGUNDOS, ([], []))
        except (ValueError, TypeError):
            continue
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
    """Promedia P y Q de cada dispositivo por bucket de 5 min y los suma entre dispositivos."""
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


def _calcular_fp_reciente_planta(lecturas_por_dispositivo: list[list[dict[str, Any]]]) -> float | None:
    """Calcula el factor de potencia medio representativo reciente de la planta.

    Prioriza el cálculo vectorial por acumulación de potencias P y Q (CAMMESA / ENRE).
    Si no existen timestamps para armar buckets, promedia los power_factor directos disponibles.
    """
    serie = _agregar_serie_planta(lecturas_por_dispositivo)
    p_kw = [b["p_kw"] for b in serie if b["p_kw"] is not None]
    q_kvar = [b["q_kvar"] for b in serie if b["q_kvar"] is not None]

    p_acum = sum(p_kw) if p_kw else 0.0
    q_acum = sum(q_kvar) if q_kvar else 0.0
    denominador = math.sqrt(p_acum**2 + q_acum**2)
    if denominador > 0:
        return abs(p_acum) / denominador

    fps: list[float] = []
    for lecturas in lecturas_por_dispositivo:
        for lec in lecturas:
            if isinstance(lec, dict) and lec.get("power_factor") is not None:
                try:
                    fps.append(float(lec["power_factor"]))
                except (ValueError, TypeError):
                    pass
    if fps:
        return sum(fps) / len(fps)

    return None


@mcp.tool()
async def datamaq_analizar_factor_potencia(
    planta_id: str,
    periodo_dias: int = 30,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Analiza el factor de potencia medio (cos φ) de la planta y calcula la compensación reactiva necesaria en kVAr.

    Marco Normativo:
        Rige bajo la Resolución ENRE 628/2024, que establece el umbral obligatorio de penalización
        en cos φ < 0.95 (equivalente a tg φ ≤ 0.329). El objetivo técnico de compensación se fija
        en cos φ = 0.96 para evitar recargos tarifarios por energía reactiva inductiva.

    Parámetros:
        planta_id: Identificador único de la planta industrial (obtenido con `datamaq_listar_plantas`).
        periodo_dias: Ventana de análisis en días (por defecto 30, mínimo recomendado para representatividad según ISO 50001).
        ctx: Contexto de ejecución FastMCP inyectado automáticamente para extracción del token Bearer del cliente.

    Payload de Salida:
        - `planta_id`: Identificador único de la planta analizada.
        - `periodo_dias`: Ventana de días analizada.
        - `fp_promedio`: Factor de potencia medio (cos φ) registrado en el período.
        - `estado_normativo`: Clasificación según Resolución ENRE 628/2024:
            - 'Conforme': cos φ ≥ 0.95 (cumple el estándar, sin penalizaciones).
            - 'Alerta': 0.85 ≤ cos φ < 0.95 (en zona de penalización bajo el nuevo régimen ENRE 628/2024).
            - 'Crítico/Penalizado': cos φ < 0.85 (recargos severos por bajo factor de potencia histórico).
            - 'Sin datos suficientes': no hay lecturas válidas de potencia en la ventana.
        - `confiabilidad_calculo`: 'CONFIABLE' o 'NO_CONFIABLE'.
        - `advertencia_critica`: Detalle de la distorsión de medición cuando la confiabilidad es 'NO_CONFIABLE', o None.
        - `qc_necesaria_kvar`: Potencia reactiva capacitiva recomendada (Q_c en kVAr) para alcanzar cos φ = 0.96.
          Es 0.0 si la planta ya se encuentra en estado Conforme.
        - `banco_comercial_sugerido_kvar`: Capacidad comercial estandarizada del banco de capacitores sugerido (0.0 si Conforme).
        - `escalones_sugeridos_kvar`: Desglose modular de pasos recomendado para el banco automático ([] si Conforme).
        - `sobrecompensacion_sostenida`: Indica si la planta operó en régimen capacitivo durante el período.
        - `advertencias_calidad`: Alertas abiertas de TI (inversión de fase o desconexión) que puedan distorsionar el cálculo.
        - `medidores`: Detalle de medidores analizados y cobertura de fases.

    Instrucción para el Asistente / LLM:
        Si `confiabilidad_calculo` es 'NO_CONFIABLE', advierta al usuario prioritariamente sobre la falla de medición
        de hardware y absténgase de recomendar compras de capacitores hasta corregir la polaridad de los TI.
    """
    token = _resolver_token(ctx)
    parametros: dict[str, Any] = {
        "planta_id": planta_id,
        "periodo_dias": periodo_dias,
    }
    try:
        resultado = await _ejecutar_peticion(
            "GET", "/api/v1/analitica/banco-capacitores/planta", token=token, params=parametros
        )
    except RuntimeError as exc:
        return {
            "error": True,
            "planta_id": planta_id,
            "mensaje": f"No se pudo obtener la analítica de factor de potencia para la planta '{planta_id}': {exc}",
        }

    try:
        recoleccion = await _recolectar_planta(planta_id, periodo_dias * 24, token)
    except Exception:
        recoleccion = {
            "advertencias_calidad": [],
            "con_error": [],
            "medidores": [],
        }

    respuesta: dict[str, Any] = dict(resultado) if isinstance(resultado, dict) else {"resultado": resultado}
    fp_promedio = respuesta.get("fp_promedio")
    if fp_promedio is None:
        estado_normativo = "Sin datos suficientes"
    elif fp_promedio >= 0.95:
        estado_normativo = "Conforme"
    elif fp_promedio >= 0.85:
        estado_normativo = "Alerta"
    else:
        estado_normativo = "Crítico/Penalizado"

    respuesta["estado_normativo"] = estado_normativo
    if estado_normativo == "Conforme":
        respuesta["qc_necesaria_kvar"] = 0.0
        respuesta["banco_comercial_sugerido_kvar"] = 0.0
        respuesta["escalones_sugeridos_kvar"] = []

    advertencias = recoleccion.get("advertencias_calidad", [])
    hay_anomalia_critica_ti = any(
        isinstance(a, dict) and a.get("tipo_alerta") in TIPOS_ALERTA_CALIDAD_TI for a in advertencias
    )

    if hay_anomalia_critica_ti:
        respuesta["confiabilidad_calculo"] = "NO_CONFIABLE"
        respuesta["advertencia_critica"] = (
            "Existe al menos un medidor con anomalía crítica de TI o potencia negativa. "
            "El cálculo de factor de potencia y compensación puede estar severamente distorsionado; "
            "resuelva la conexión física antes de cotizar bancos de capacitores."
        )
    else:
        respuesta["confiabilidad_calculo"] = "CONFIABLE"
        respuesta["advertencia_critica"] = None

    respuesta["advertencias_calidad"] = advertencias
    respuesta["dispositivos_con_error"] = recoleccion.get("con_error", [])
    respuesta["medidores"] = recoleccion.get("medidores", [])
    return _sin_ubicacion(respuesta)


@mcp.tool()
async def datamaq_reportar_consumo_periodo(
    planta_id: str,
    desde: str | None = None,
    hasta: str | None = None,
    dias: int | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Genera un reporte consolidado de consumo energético y segregación por franjas horarias para una planta industrial.

    Analiza la energía activa total (kWh) y reactiva inductiva (kVArh) consumida por la planta en un período determinado,
    discriminando los bloques tarifarios oficiales (Punta, Resto y Valle) según el marco regulatorio argentino y el
    cuadro tarifario de la distribuidora concesionaria (Edesur, Edenor, Edelap), y calculando el factor de potencia medio ponderado (cos φ).

    Marco Regulatorio y Topología:
        - Resuelve automáticamente los medidores frontera de la acometida de la planta mediante el árbol unifilar.
        - Franjas horarias oficiales en hora local (America/Argentina/Buenos_Aires, UTC-3):
            * Valle: 23:00 a 05:00 (todos los días).
            * Punta: 18:00 a 23:00 (lunes a viernes hábiles).
            * Resto: 05:00 a 18:00 (lunes a viernes) y 05:00 a 23:00 (fines de semana).
        - Si la planta opera bajo contrato de capacidad única (sin discriminación horaria) o no posee
          cuadro tarifario configurado en la acometida, retorna determinísticamente `estado_franjas="franjas_no_configuradas"`,
          reportando el consumo total acumulado y `null` en punta/resto/valle sin inventar horas.

    Parámetros:
        planta_id: Identificador único de la planta industrial (obtenido previamente mediante `datamaq_listar_plantas`).
        desde: Fecha/hora de inicio en formato ISO 8601 (opcional, ej. "2026-10-01T00:00:00Z").
        hasta: Fecha/hora de fin en formato ISO 8601 (opcional, ej. "2026-10-31T23:59:59Z").
        dias: Ventana de días hacia atrás a analizar si no se especifica `desde` (por defecto 30).
        ctx: Contexto de ejecución FastMCP inyectado automáticamente para extracción del token Bearer del cliente.

    Interpretación de la Respuesta:
        - `energia_activa_total_kwh`: Energía activa total consumida en el período (kWh).
        - `energia_reactiva_total_kvarh`: Energía reactiva total inductiva consumida (kVArh).
        - `energia_punta_kwh`, `energia_resto_kwh`, `energia_valle_kwh`: Consumo segregado por franja horaria (o `null` si no aplican franjas).
        - `factor_potencia_medio`: cos φ medio ponderado del período. Si es inferior a 0.95 (Res. ENRE 628/2024), la planta está expuesta a penalizaciones.
        - `estado_franjas`: "configuradas" si cuenta con cuadro tarifario con franjas horarias, o "franjas_no_configuradas".
        - `distribuidora` y `tarifa`: Concesionaria y categoría tarifaria aplicadas.
        - `dispositivos_involucrados`: Lista de device_ids de los medidores frontera de la acometida considerados.
        - `descargo_tecnico`: Aclaración técnica sobre el cálculo realizado y cuadro tarifario aplicado.

    Returns:
        Diccionario con el balance energético del período, consumos por franja, factor de potencia y metadatos técnicos.
    """
    token = _resolver_token(ctx)
    params: dict[str, Any] = {}
    if desde:
        params["desde"] = desde
    if hasta:
        params["hasta"] = hasta
    if dias is not None:
        params["dias"] = dias

    resultado = await _ejecutar_peticion(
        "GET",
        f"/api/v1/analitica/consumo-periodo/{planta_id}",
        token=token,
        params=params,
    )
    if isinstance(resultado, dict):
        return _sin_ubicacion(resultado)
    return {"resultado": _sin_ubicacion(resultado)}


@mcp.tool()
async def datamaq_consultar_calidad_enre628(
    planta_id: str,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Evalúa la calidad del factor de potencia reciente bajo la Resolución ENRE 628/2024.

    Determina la zona del semáforo normativo para la planta industrial:
    - Verde: cos φ >= 0.95 (cumplimiento normativo y libre de penalización).
    - Amarillo: 0.85 <= cos φ < 0.95 (zona preventiva de apercibimiento / recargos futuros).
    - Rojo: cos φ < 0.85 (zona de penalización contractual activa y recargos severos).

    Unidades físicas reportadas:
    - `fp_reciente`: cos φ adimensional (rango 0.00 a 1.00).
    - `recargo_proyectado_ars`: en ARS (Pesos Argentinos), proyección de recargo tarifario. `null` si no se calculó
      o si el rol del usuario no incluye la lectura de importes (no significa que no haya recargo).
    - `horas_bajo_fp`: en horas (tiempo acumulado con factor de potencia inferior a 0.95).

    Manejo defensivo y fallbacks:
    - Si no hay lecturas de telemetría de 24h, utiliza el historial de penalizaciones de los últimos 7 días como fallback normativo.
    - Si la planta no posee mediciones ni penalizaciones, o si la API retorna 404/vacío, devuelve una estructura válida con advertencia explícita en lugar de propagar excepciones 500 al cliente.

    Args:
        planta_id: Identificador único de la planta industrial (obtenido con `datamaq_listar_plantas`).
        ctx: Contexto de ejecución FastMCP inyectado automáticamente para extracción del token Bearer.

    Returns:
        Diccionario estructurado con la zona del semáforo, estado normativo, factor de potencia representativo,
        recargo proyectado en ARS, horas bajo umbral normativo, acciones técnicas recomendadas y descargo normativo.
    """
    token = _resolver_token(ctx)

    penalizaciones_resp: dict[str, Any] = {}
    advertencia_penalizaciones: str | None = None
    try:
        resp_penal = await _ejecutar_peticion(
            "GET",
            "/api/v1/analitica/penalizaciones/planta",
            token=token,
            params={"planta_id": planta_id, "periodo_dias": 7},
        )
        if isinstance(resp_penal, dict):
            penalizaciones_resp = resp_penal
    except Exception as exc:
        advertencia_penalizaciones = f"Analítica de penalizaciones no disponible: {exc}"

    advertencia_telemetria: str | None = None
    lecturas_dispositivos: list[list[dict[str, Any]]] = []
    try:
        recoleccion = await _recolectar_planta(planta_id, 24, token)
        lecturas_dispositivos = recoleccion.get("lecturas_por_dispositivo", [])
    except Exception as exc:
        advertencia_telemetria = f"Telemetría reciente no disponible: {exc}"

    fp_reciente = _calcular_fp_reciente_planta(lecturas_dispositivos)

    # None: la API no lo calculó o el rol del usuario no ve importes. Un 0.0 diría que no hay recargo.
    recargo_ars: float | None = None
    if isinstance(penalizaciones_resp, dict):
        recargo_raw = penalizaciones_resp.get("penalizacion_estimada_ars")
        recargo_ars = float(recargo_raw) if recargo_raw is not None else None

    horas_bajo_raw = penalizaciones_resp.get("horas_bajo_fp") if isinstance(penalizaciones_resp, dict) else None
    horas_bajo: float | None = float(horas_bajo_raw) if horas_bajo_raw is not None else None

    fp_eval: float | None = None
    if fp_reciente is not None:
        fp_eval = round(fp_reciente, 3)
    elif horas_bajo is not None:
        fp_eval = 0.80 if horas_bajo > 0 else 0.96

    advertencias: list[str] = []
    if advertencia_penalizaciones:
        advertencias.append(advertencia_penalizaciones)
    if advertencia_telemetria:
        advertencias.append(advertencia_telemetria)

    if fp_eval is None:
        zona = "Sin datos"
        estado = "Sin datos suficientes"
        acciones = (
            "La planta no posee mediciones recientes de telemetría ni registros en el módulo de penalizaciones. "
            "Verificar conexión física de medidores y configuración unifilar."
        )
        advertencias.append("Sin mediciones recientes ni historial de penalizaciones disponible para la planta.")
    elif fp_eval >= 0.95:
        zona = "Verde"
        estado = "Optimo"
        acciones = (
            "Factor de potencia en cumplimiento con Res. ENRE 628/2024 (cos φ >= 0.95). Mantener monitoreo preventivo."
        )
    elif fp_eval >= 0.85:
        zona = "Amarillo"
        estado = "Alerta Preventiva"
        acciones = (
            "cos φ en rango intermedio (0.85 a 0.94). Planificar compensación reactiva "
            "adicional para evitar recargos normativos futuros bajo ENRE 628/2024."
        )
    else:
        zona = "Rojo"
        estado = "Penalizacion Activa"
        acciones = (
            "cos φ inferior al umbral contractual de 0.85. Inspección urgente de banco "
            "automático de capacitores para cortar recargos inmediatos en factura."
        )

    if fp_reciente is None and fp_eval is not None:
        advertencias.append(
            "Sin lecturas de telemetría en las últimas 24h; evaluación estimada a partir del historial de penalizaciones (7 días)."
        )

    payload: dict[str, Any] = {
        "planta_id": planta_id,
        "normativa": "Res. ENRE 628/2024",
        "zona_semaforo": zona,
        "estado": estado,
        "fp_reciente": fp_eval,
        "recargo_proyectado_ars": recargo_ars,
        "horas_bajo_fp": horas_bajo,
        "acciones_recomendadas": acciones,
        "descargo_normativo": (
            "Los valores de recargo son proyectados según los cuadros vigentes de la distribuidora "
            "concesionaria (Res. ENRE 628/2024 y normativas provinciales aplicables) y no constituyen "
            "liquidación fiscal definitiva."
        ),
    }

    if advertencias:
        payload["advertencia"] = " | ".join(advertencias)

    return _sin_ubicacion(payload)


@mcp.tool()
async def datamaq_consultar_alertas(
    planta_id: str,
    solo_abiertas: bool = True,
    ctx: Context | None = None,
) -> list[dict[str, Any]]:
    """Consulta el historial de alertas eléctricas, operativas y metrológicas de una planta industrial.

    Identifica y aisla los eventos de anomalía en los medidores de la planta especificada, enriqueciendo
    cada alerta con el tag descriptivo del medidor (`dispositivo_tag`) y garantizando aislamiento multitenant.

    Tipos de alerta diagnosticados:
    - `BAJO_FACTOR_POTENCIA`: Factor de potencia medio por debajo del umbral regulatorio (Res. ENRE 628/2024 cos φ < 0.95)
      o contractual histórico (cos φ < 0.85).
    - `SOBRECOMPENSACION_REACTIVA`: Inyección capacitiva indebida a la red por banco descalibrado (Q < 0, cos φ capacitivo).
    - `TI_INVERTIDO`: Transformador de intensidad conectado en contrafase (potencia activa negativa anómala).
    - `TI_DESCONECTADO`: Falta de señal de corriente en fase bajo carga activa.
    - `TENSION_FUERA_DE_RANGO`: Desviación de tensión superior al límite de tolerancia de red (+10% / -10%).
    - `DISPOSITIVO_OFFLINE`: Pérdida de comunicación o enlace del concentrador/medidor por más de 15 minutos.

    Privacidad y DLP (Ley 25.326 / ISO 27001):
    - Se eliminan coordenadas geográficas, direcciones postales y datos de contacto en las respuestas.

    Args:
        planta_id: Identificador único de la planta industrial (obtenido con `datamaq_listar_plantas`).
        solo_abiertas: Si es True, retorna solo alertas activas no resueltas. Si es False, incluye históricas resueltas.
        ctx: Contexto de ejecución FastMCP inyectado automáticamente para extracción del token Bearer.

    Returns:
        Lista de alertas ordenadas cronológicamente, con ID, tipo, severidad, mensaje, dispositivo_id,
        dispositivo_tag y marcas temporales (creada_en, resuelta_en).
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

    if not dispositivos_map:
        return []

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
async def datamaq_consultar_penalizaciones(
    planta_id: str,
    periodo_dias: int = 7,
    periodo_facturacion: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Obtiene el acumulado estimado de recargos y penalizaciones por bajo factor de potencia (cos phi).

    Evalúa los intervalos donde el factor de potencia global de la planta desciende por debajo
    del umbral contractual (0.85) o regulatorio (Res. ENRE 628/2024 cos phi < 0.95), calculando
    las horas totales bajo penalización y el monto estimado en pesos ($ ARS) según el régimen tarifario.

    Parámetros de ventana y facturación:
    - `periodo_dias`: Ventana móvil de análisis en días (1 a 30 días, por defecto 7 días).
    - `periodo_facturacion`: Opcional (formato 'AAAA-MM', ej. '2026-10'). Si se especifica, la cifra
      proviene exclusivamente de la factura oficial verificada de la distribuidora para ese período.

    Marco Regulatorio y Técnico:
    - Resolución ENRE 628/2024: Exigencia de factor de potencia medio inductivo >= 0.95 y penalización
      por inyección capacitiva a la red pública (cos phi capacitivo).
    - Régimen de Distribuidoras (Edenor / Edesur / provinciales): Recargo porcentual sobre la facturación
      de potencia y energía activa cuando cos phi < 0.85 (umbral histórico de aplicación comercial).

    Privacidad y DLP (Ley 25.326 / ISO 27001):
    - Se eliminan coordenadas geográficas, direcciones postales y datos de contacto en la respuesta.

    Descargo Legal y Técnico:
    - Las cifras calculadas sobre telemetría viva constituyen estimaciones metrológicas preliminares.
      Los valores vinculantes y liquidaciones definitivas corresponden a la factura emitida por la distribuidora.

    Args:
        planta_id: Identificador único de la planta industrial (obtenido con `datamaq_listar_plantas`).
        periodo_dias: Ventana de análisis en días (1 a 30 días, por defecto 7).
        periodo_facturacion: Período de facturación en formato 'AAAA-MM' (ej. '2026-10').
        ctx: Contexto de ejecución FastMCP inyectado automáticamente para extracción del token Bearer.

    Returns:
        Diccionario con el estado de cálculo, horas bajo FP, intervalos afectados, monto estimado en ARS,
        distribuidora, tarifa y descargo técnico normativo.
    """
    if periodo_dias < 1 or periodo_dias > 30:
        raise ValueError("El parámetro periodo_dias debe estar comprendido entre 1 y 30 días.")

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
        payload = dict(resultado)
    else:
        payload = {"resultado": resultado}

    payload.setdefault(
        "descargo_tecnico",
        "Estimación metrológica según telemetría SSOT. Sujeta a liquidación de la distribuidora y Res. ENRE 628/2024.",
    )
    return _sin_ubicacion(payload)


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
    Permite evaluar el desempeño frente al umbral tarifario contractual (0.85) y normativo ENRE 628/2024 (0.95).

    Privacidad y DLP (Ley 25.326 / ISO 27001):
    - Se eliminan coordenadas geográficas, direcciones postales y datos de contacto en las respuestas.

    Descargo Legal y Técnico:
    - Información obtenida por agregación de telemetría viva de campo con fines de diagnóstico y gestión energética.

    Args:
        planta_id: Identificador único de la planta industrial (obtenido con `datamaq_listar_plantas`).
        horas: Cantidad de horas recientes a consultar (1 a 720 horas, por defecto 24).
        ctx: Contexto de ejecución FastMCP inyectado automáticamente para extracción del token Bearer.

    Returns:
        Diccionario con potencias activa y reactiva (promedio y máxima), factor de potencia medio,
        cobertura porcentual, medidores analizados, advertencias de calidad y de datos.
    """
    if horas < 1 or horas > 720:
        raise ValueError("El parámetro horas debe estar comprendido entre 1 y 720 horas.")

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
        "potencia_activa_promedio_kw": round(sum(p_kw) / len(p_kw), 2) if p_kw else None,
        "potencia_activa_max_kw": round(max(p_kw), 2) if p_kw else None,
        "potencia_reactiva_promedio_kvar": round(sum(q_kvar) / len(q_kvar), 2) if q_kvar else None,
        "potencia_reactiva_max_kvar": round(max(q_kvar), 2) if q_kvar else None,
        "factor_potencia_promedio": round(fp_global, 3) if fp_global is not None else None,
        "descargo_tecnico": "Mediciones de telemetría viva SSOT. Sujetas a conectividad de medidores y Res. ENRE 628/2024.",
    }
    if cobertura_puntos_pct < 80.0:
        respuesta["advertencia_datos"] = "Datos incompletos (<80% de cobertura)"

    return _sin_ubicacion(respuesta)


def _calcular_desbalances_fase(
    lista_lecturas: list[dict[str, Any]],
) -> tuple[list[float], list[float], int, int]:
    """Calcula desbalances porcentuales de tensión y corriente y cuenta anomalías fuera de norma."""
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

    return desbalances_tension, desbalances_corriente, anomalias_sobretension, anomalias_subtension


@mcp.tool()
async def datamaq_diagnosticar_anomalias_electricas(
    dispositivo_id: str,
    horas: int = 24,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Evalúa desbalances de fase y anomalías de tensión y corriente en un medidor eléctrico.

    Analiza las lecturas instantáneas y alertas del medidor en la ventana especificada,
    detectando desbalances de tensión y corriente superiores al umbral crítico del 15%
    (estándar IEEE 1159), subtensiones (<198 V), sobretensiones (>242 V) y alertas abiertas.

    Precondiciones:
    - `dispositivo_id` debe ser un identificador único válido (UUID o MAC) del medidor o equipo.
    - Se requiere token Bearer o variable DATAMAQ_AUTH_TOKEN configurada.

    Marco Normativo y Algoritmo:
    - Desbalance de tensión calculado según definición NEMA / IEEE: desviación máxima respecto
      al promedio trifásico dividida por la tensión promedio.
    - Desbalance de corriente evaluado sobre regímenes de carga efectiva (corriente media > 1.0 A).
    - Detección de anomalías de tensión nominal en base 220 V ± 10% (rango admisible 198 V a 242 V).

    Descargo Legal y Técnico:
    - Diagnóstico metrológico basado en telemetría instantánea viva. Sujeto a continuidad
      de comunicación del medidor y validación presencial en campo.

    Args:
        dispositivo_id: Identificador único (UUID o MAC) del medidor.
        horas: Ventana temporal de análisis en horas (1 a 720 horas, por defecto 24).
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.

    Returns:
        Diccionario con desbalances máximos y promedio de tensión y corriente, conteo de
        anomalías de tensión, alertas activas y diagnóstico operativo en lenguaje claro.
    """
    if horas < 1 or horas > 720:
        raise ValueError("El parámetro horas debe estar comprendido entre 1 y 720 horas.")

    token = _resolver_token(ctx)

    advertencia_telemetria: str | None = None
    try:
        lecturas_resp = await _ejecutar_peticion(
            "GET",
            f"/api/v1/telemetria/instantaneous/{dispositivo_id}",
            token=token,
            params={"hours": horas, "granularity": "auto", "limit": 5000},
        )
    except Exception as exc:
        lecturas_resp = []
        advertencia_telemetria = f"Telemetría no disponible: {exc}"

    try:
        alertas_resp = await _ejecutar_peticion(
            "GET",
            "/api/v1/alertas",
            token=token,
            params={"device_id": dispositivo_id, "solo_abiertas": True, "limit": 100},
        )
    except Exception:
        alertas_resp = []

    alertas = alertas_resp if isinstance(alertas_resp, list) else []
    lista_lecturas = lecturas_resp if isinstance(lecturas_resp, list) else []

    (
        desbalances_v,
        desbalances_c,
        sobretensiones,
        subtensiones,
    ) = _calcular_desbalances_fase(lista_lecturas)

    max_desbalance_v = max(desbalances_v) if desbalances_v else 0.0
    prom_desbalance_v = (sum(desbalances_v) / len(desbalances_v)) if desbalances_v else 0.0
    max_desbalance_c = max(desbalances_c) if desbalances_c else 0.0

    umbral_excedido = max_desbalance_v > 15.0 or max_desbalance_c > 15.0

    alertas_limpias = [
        {
            "tipo_alerta": a.get("tipo_alerta"),
            "severidad": a.get("severidad"),
            "mensaje": a.get("mensaje"),
            "fecha_inicio": a.get("fecha_inicio"),
        }
        for a in alertas
        if isinstance(a, dict)
    ]

    if not lista_lecturas and advertencia_telemetria:
        diagnostico = f"Sin lecturas de telemetría disponibles en el período ({advertencia_telemetria})."
    elif not lista_lecturas:
        diagnostico = "Sin lecturas de telemetría registradas en la ventana temporal especificada."
    elif umbral_excedido or sobretensiones > 0 or subtensiones > 0:
        diagnostico = (
            "Calidad de suministro degradada: se detectaron desbalances superiores al 15% o tensiones fuera de norma."
        )
    else:
        diagnostico = "Parámetros eléctricos dentro de tolerancia operativa normal."

    resultado: dict[str, Any] = {
        "dispositivo_id": dispositivo_id,
        "horas_analizadas": horas,
        "muestras_analizadas": len(lista_lecturas),
        "desbalance_tension_max_pct": round(max_desbalance_v, 2),
        "desbalance_tension_promedio_pct": round(prom_desbalance_v, 2),
        "desbalance_corriente_max_pct": round(max_desbalance_c, 2),
        "supera_umbral_critico_15_pct": umbral_excedido,
        "anomalias_sobretension_count": sobretensiones,
        "anomalias_subtension_count": subtensiones,
        "alertas_abiertas_count": len(alertas_limpias),
        "alertas_abiertas": alertas_limpias,
        "diagnostico": diagnostico,
        "descargo_tecnico": (
            "Diagnóstico metrológico basado en telemetría instantánea y estándar IEEE 1159 / ENRE. "
            "Valores sujetos a continuidad de comunicación del medidor."
        ),
    }
    if advertencia_telemetria:
        resultado["advertencia_telemetria"] = advertencia_telemetria

    return _sin_ubicacion(resultado)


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
    if not planta_id or not planta_id.strip():
        raise ValueError("planta_id no puede ser vacío.")
    if anio is not None and (anio < 2000 or anio > 2100):
        raise ValueError("anio debe ser un año calendario de cuatro dígitos válido (ej. 2026).")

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
            "total_facturado_ars": f.get("importe_total_ars")
            or f.get("total_facturado_ars")
            or f.get("importeTotalArs")
            or 0.0,
            "cargos_potencia_ars": f.get("importe_potencia_ars")
            or f.get("cargos_potencia_ars")
            or f.get("importePotenciaArs")
            or 0.0,
            "cargos_energia_ars": f.get("importe_energia_ars")
            or f.get("cargos_energia_ars")
            or f.get("importeEnergiaArs")
            or 0.0,
            "recargo_exceso_ars": f.get("recargo_exceso_ars") or f.get("recargoExcesoArs") or 0.0,
            "penalizacion_reactiva_ars": f.get("penalizacion_reactiva_ars") or f.get("penalizacionReactivaArs") or 0.0,
            "otros_impuestos_ars": f.get("importe_impuestos_ars")
            or f.get("importeImpuestosArs")
            or f.get("otros_cargos_impuestos_ars")
            or 0.0,
            "csc_kw": f.get("potencia_contratada_punta_kw") or f.get("potenciaContratadaPuntaKw") or f.get("csc_kw"),
            "adquirida_kw": f.get("potencia_adquirida_punta_kw")
            or f.get("potenciaAdquiridaPuntaKw")
            or f.get("adquirida_kw"),
        }
        facturas_filtradas.append(item)

    return _sin_ubicacion(facturas_filtradas)


@mcp.tool()
def datamaq_auditar_balance_factura(
    total_facturado_ars: float,
    cargo_potencia_ars: float,
    cargo_energia_ars: float,
    recargo_exceso_ars: float = 0.0,
    penalizacion_reactiva_ars: float = 0.0,
    otros_impuestos_ars: float = 0.0,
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
        "descargo_normativo": (
            "Auditoría contable determinista conforme a la Política de Ingesta Multicanal DataMaq "
            "(tolerancia máxima de redondeo de $1,00 ARS)."
        ),
    }


def main() -> None:
    """Punto de entrada principal para ejecutar el servidor MCP en modo stdio."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
