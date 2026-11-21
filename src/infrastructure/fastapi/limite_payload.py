"""src/infrastructure/fastapi/limite_payload.py — Middleware anti-DoS de límite de tamaño de payload (Control A.8.26)."""

import structlog
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.infrastructure.fastapi.ip_cliente import extraer_ip_cliente
from src.infrastructure.settings.config import Settings

logger = structlog.get_logger("security")

RUTAS_PAYLOAD_AMPLIADO = (
    "/api/v1/analitica/facturas",
    "/api/v1/facturas",
)


class PayloadDemasiadoGrandeError(Exception):
    """Excepción interna lanzada cuando un cuerpo en streaming supera el límite."""

    def __init__(self, bytes_recibidos: int, max_permitido: int) -> None:
        self.bytes_recibidos = bytes_recibidos
        self.max_permitido = max_permitido
        super().__init__(f"Payload Too Large: {bytes_recibidos} > {max_permitido}")


class LimitePayloadMiddleware:
    """Interrumpe tempranamente peticiones con cuerpos que exceden los límites máximos permitidos."""

    def __init__(self, app: ASGIApp, settings: Settings | None = None) -> None:
        self.app = app
        self._max_general = settings.MAX_PAYLOAD_BYTES_GENERAL if settings else 2 * 1024 * 1024
        self._max_facturas = settings.MAX_PAYLOAD_BYTES_FACTURAS if settings else 10 * 1024 * 1024

    def _obtener_limite(self, path: str) -> int:
        for prefijo in RUTAS_PAYLOAD_AMPLIADO:
            if path.startswith(prefijo):
                return self._max_facturas
        return self._max_general

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        if method in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        max_permitido = self._obtener_limite(path)
        client_ip = extraer_ip_cliente(scope)

        # 1. Verificación inmediata de cabecera Content-Length
        headers = dict(scope.get("headers", []))
        content_length_raw = headers.get(b"content-length")
        if content_length_raw:
            try:
                content_length = int(content_length_raw.decode("ascii", "replace").strip())
                if content_length > max_permitido:
                    logger.warning(
                        "payload_demasiado_grande",
                        path=path,
                        metodo=method,
                        content_length=content_length,
                        max_permitido=max_permitido,
                        ip=client_ip,
                    )
                    response = JSONResponse(
                        status_code=413,
                        content={
                            "detail": (
                                f"Payload Too Large: el tamaño del cuerpo ({content_length} bytes) "
                                f"excede el límite permitido de {max_permitido} bytes"
                            )
                        },
                    )
                    await response(scope, receive, send)
                    return
            except ValueError:
                pass

        # 2. Verificación en streaming / chunked bodies
        bytes_recibidos = 0

        async def receive_con_limite() -> Message:
            nonlocal bytes_recibidos
            message = await receive()
            if message["type"] == "http.request":
                cuerpo = message.get("body", b"")
                bytes_recibidos += len(cuerpo)
                if bytes_recibidos > max_permitido:
                    logger.warning(
                        "payload_chunked_excedido",
                        path=path,
                        metodo=method,
                        bytes_recibidos=bytes_recibidos,
                        max_permitido=max_permitido,
                        ip=client_ip,
                    )
                    raise PayloadDemasiadoGrandeError(bytes_recibidos, max_permitido)
            return message

        try:
            await self.app(scope, receive_con_limite, send)
        except PayloadDemasiadoGrandeError as exc:
            response = JSONResponse(
                status_code=413,
                content={
                    "detail": (
                        f"Payload Too Large: el cuerpo en streaming ({exc.bytes_recibidos} bytes) "
                        f"excede el límite permitido de {exc.max_permitido} bytes"
                    )
                },
            )
            await response(scope, receive, send)
