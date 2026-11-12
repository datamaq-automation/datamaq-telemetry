"""src/infrastructure/fastapi/ws_metrics.py — Métricas de observabilidad de conexiones WebSocket."""

from typing import Any


class WebSocketMetrics:
    def __init__(self) -> None:
        self.total_conexiones: int = 0
        self.total_desconexiones: int = 0
        self.total_broadcasts: int = 0
        self.ultimo_broadcast_en: str | None = None
        self.ultimo_topico: str | None = None
        self.ultimo_payload_bytes: int = 0
        self.total_mensajes_enviados_ok: int = 0
        self.total_mensajes_fallidos: int = 0

    def to_dict(self, clientes_activos: int) -> dict[str, Any]:
        return {
            "clientes_activos": clientes_activos,
            "total_conexiones": self.total_conexiones,
            "total_desconexiones": self.total_desconexiones,
            "total_broadcasts": self.total_broadcasts,
            "ultimo_broadcast_en": self.ultimo_broadcast_en,
            "ultimo_topico": self.ultimo_topico,
            "ultimo_payload_bytes": self.ultimo_payload_bytes,
            "total_mensajes_enviados_ok": self.total_mensajes_enviados_ok,
            "total_mensajes_fallidos": self.total_mensajes_fallidos,
        }


ws_metrics = WebSocketMetrics()
