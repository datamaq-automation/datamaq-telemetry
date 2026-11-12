"""tools/mcp/server.py — Servidor MCP (Model Context Protocol) para DataMaq.

Expone herramientas de diagnóstico y analítica energética para Claude Desktop y Claude Code
utilizando FastMCP sobre transporte stdio y cliente HTTP httpx.
"""

import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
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


def main() -> None:
    """Punto de entrada principal para ejecutar el servidor MCP en modo stdio."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
