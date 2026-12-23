"""tests/integration/test_mcp_url_instancia.py — El MCP montado en la API llama a su propia instancia, no a la de producción (#319).

Staging y producción comparten la VPS. Los tests reproducen ese caso: la carpeta de producción existe, `APP_ENV` es
`production` y no hay `DATAMAQ_API_URL`. El servidor es un uvicorn real, porque la URL sale del socket que atiende.
"""

import asyncio
import os
import threading
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from tools.mcp import server as mcp_server

CABECERAS = {
    "Accept": "application/json, text/event-stream",
    "Authorization": "Bearer token-de-prueba",
    # El cliente no elige la instancia: este Host se ignora.
    "Host": "127.0.0.1:8885",
}


@pytest.fixture(autouse=True)
def vps_compartida(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    existe = os.path.exists
    monkeypatch.setattr(os.path, "exists", lambda ruta: ruta == "/var/www/datamaq-telemetry" or existe(ruta))
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("DATAMAQ_API_URL", raising=False)
    monkeypatch.delenv("DATAMAQ_AUTH_TOKEN", raising=False)
    mcp_server.set_client(None)
    yield


@pytest.fixture
def instancia() -> Iterator[SimpleNamespace]:
    recibidas: list[tuple[str, str | None]] = []

    async def api(request: Request) -> JSONResponse:
        recibidas.append((request.url.path, request.headers.get("authorization")))
        return JSONResponse([])

    mcp = FastMCP("prueba", stateless_http=True, json_response=True, streamable_http_path="/")
    mcp.settings.transport_security = None
    mcp.add_tool(mcp_server.datamaq_listar_plantas)
    mcp_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(_: Starlette):
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    app = Starlette(routes=[Route("/api/{ruta:path}", api), Mount("/mcp", mcp_app)], lifespan=lifespan)
    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    limite = time.monotonic() + 10
    while not servidor.started and time.monotonic() < limite:
        time.sleep(0.02)
    assert servidor.started
    puerto = servidor.servers[0].sockets[0].getsockname()[1]
    try:
        yield SimpleNamespace(url=f"http://127.0.0.1:{puerto}", recibidas=recibidas)
    finally:
        servidor.should_exit = True
        hilo.join(timeout=10)


def _llamar_herramienta(url: str) -> dict:
    respuesta = httpx.post(
        f"{url}/mcp/",
        headers=CABECERAS,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "datamaq_listar_plantas", "arguments": {}},
        },
        timeout=10,
    )
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()["result"]


@pytest.mark.network  # solo loopback: el test llama a su propio servidor
def test_el_mcp_montado_llama_a_su_propia_instancia(instancia: SimpleNamespace) -> None:
    resultado = _llamar_herramienta(instancia.url)
    assert not resultado.get("isError"), resultado
    assert len(instancia.recibidas) == 1
    ruta, autorizacion = instancia.recibidas[0]
    assert ruta.startswith("/api/v1/")
    assert autorizacion == "Bearer token-de-prueba"


def test_datamaq_api_url_tiene_prioridad(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATAMAQ_API_URL", "https://api.ejemplo.test/")
    assert mcp_server._resolver_url_api() == "https://api.ejemplo.test"


@pytest.mark.parametrize("valor", [None, "", "  "])
def test_sin_request_ni_variable_falla_y_no_usa_produccion(monkeypatch: pytest.MonkeyPatch, valor: str | None) -> None:
    if valor is not None:
        monkeypatch.setenv("DATAMAQ_API_URL", valor)
    monkeypatch.setenv("DATAMAQ_AUTH_TOKEN", "token-de-prueba")
    with pytest.raises(RuntimeError, match="DATAMAQ_API_URL"):
        asyncio.run(mcp_server.datamaq_listar_plantas())


@pytest.mark.parametrize(
    ("servidor", "esperada"),
    [
        (("127.0.0.1", 8886), "http://127.0.0.1:8886"),
        (("::1", 8886), "http://[::1]:8886"),
        (("/run/api.sock", None), None),
        (None, None),
    ],
)
def test_url_segun_el_socket(monkeypatch: pytest.MonkeyPatch, servidor: tuple | None, esperada: str | None) -> None:
    request = SimpleNamespace(scope={"server": servidor})
    contexto = SimpleNamespace(request_context=SimpleNamespace(request=request))
    monkeypatch.setattr(mcp_server.mcp, "get_context", lambda: contexto)
    assert mcp_server._url_instancia_que_atiende() == esperada
