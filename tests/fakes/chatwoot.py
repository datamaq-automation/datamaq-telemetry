"""tests/fakes/chatwoot.py — Chatwoot simulado: reproduce lo leído en el código de v4.21.0 (#325)."""

import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

BANDEJA, CUENTA, TOKEN = "bandeja-secreta", "1", "token-secreto"
AGENTE, ROBOT = {"id": 5, "name": "Agente", "type": "user"}, {"id": 1, "name": "Postventa", "type": "agent_bot"}
_PUBLICA = re.compile(rf"/public/api/v1/inboxes/{BANDEJA}/contacts(?:/([^/]+)/conversations(?:/(\d+)(/messages)?)?)?")
_PRIVADA = re.compile(rf"/api/v1/accounts/{CUENTA}/conversations/(\d+)/(messages|toggle_status|custom_attributes)")


@dataclass
class Conversacion:
    numero: int
    origen: str
    estado: str = "pending"  # el bot asignado a la bandeja las hace nacer así
    mensajes: list[dict[str, Any]] = field(default_factory=list)
    atributos: dict[str, Any] = field(default_factory=dict)


class ChatwootFalso:
    def __init__(self) -> None:
        self.contactos: dict[str, dict[str, Any]] = {}
        self.conversaciones: dict[str, Conversacion] = {}
        self.pedidos: list[str] = []
        self.falla: dict[str, int | Exception] = {}  # fragmento de ruta → código o excepción
        self.pierde_respuesta = False  # guarda el mensaje, pero quien lo mandó no se entera
        self._proximo_id = 100

    @property
    def transporte(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._atender)

    @property
    def unica(self) -> Conversacion:
        (conversacion,) = self.conversaciones.values()
        return conversacion

    def agregar(self, conversacion: Conversacion, tipo: int, texto: str, **mas: Any) -> dict[str, Any]:
        self._proximo_id += 1
        mensaje = {
            "id": self._proximo_id,
            "content": texto,
            "message_type": tipo,
            "content_attributes": {},
            "created_at": 1_798_000_000 + self._proximo_id,
            "private": False,
            **mas,
        }
        conversacion.mensajes.append(mensaje)
        if tipo == 0 and conversacion.estado == "resolved":
            conversacion.estado = "pending"
        return mensaje

    def contesta_una_persona(self, texto: str, **mas: Any) -> dict[str, Any]:
        """No cambia el estado: Chatwoot deja `pending` aunque escriba una persona."""
        return self.agregar(self.unica, 1, texto, sender=AGENTE, **mas)

    def _atender(self, pedido: httpx.Request) -> httpx.Response:
        ruta = pedido.url.path
        self.pedidos.append(f"{pedido.method} {ruta}")
        for fragmento, falla in self.falla.items():
            if fragmento in ruta:
                if isinstance(falla, Exception):
                    raise falla
                return httpx.Response(falla)
        cuerpo = json.loads(pedido.content) if pedido.content else {}
        publica, privada = _PUBLICA.fullmatch(ruta), _PRIVADA.fullmatch(ruta)
        if publica:
            return self._por_la_publica(pedido.method, publica, cuerpo)
        if privada and pedido.headers.get("api_access_token") == TOKEN:
            return self._como_robot(privada, cuerpo)
        return httpx.Response(401 if privada else 404)

    def _por_la_publica(self, metodo: str, ruta: re.Match[str], cuerpo: dict[str, Any]) -> httpx.Response:
        origen, numero, mensajes = ruta.groups()
        if origen is None:
            self.contactos.setdefault(cuerpo["source_id"], cuerpo)
            return httpx.Response(200, json={"source_id": cuerpo["source_id"], "id": 1})
        if origen not in self.contactos:
            return httpx.Response(404)
        if numero is None:
            nueva = Conversacion(len(self.conversaciones) + 1, origen)
            conversacion = self.conversaciones.setdefault(origen, nueva)
            return httpx.Response(200, json=self._ver(conversacion))
        actual = self.conversaciones.get(origen)
        if actual is None or actual.numero != int(numero):
            return httpx.Response(404)
        if mensajes and metodo == "POST":
            return self._responder(self.agregar(actual, 0, cuerpo["content"], sender={"type": "contact"}))
        return httpx.Response(200, json=self._ver(actual))

    def _como_robot(self, ruta: re.Match[str], cuerpo: dict[str, Any]) -> httpx.Response:
        numero, accion = ruta.groups()
        conversacion = next(c for c in self.conversaciones.values() if c.numero == int(numero))
        if accion == "messages":
            privado = {"private": cuerpo["private"]}
            return self._responder(self.agregar(conversacion, 1, cuerpo["content"], sender=ROBOT, **privado))
        if accion == "toggle_status":
            conversacion.estado = cuerpo["status"]
        else:
            conversacion.atributos = cuerpo["custom_attributes"]
        return httpx.Response(200, json={})

    def _responder(self, mensaje: dict[str, Any]) -> httpx.Response:
        if self.pierde_respuesta:
            self.pierde_respuesta = False
            raise httpx.ReadTimeout("sin respuesta")
        return httpx.Response(200, json=mensaje)

    @staticmethod
    def _ver(conversacion: Conversacion) -> dict[str, Any]:
        visibles = [m for m in conversacion.mensajes if not m["private"] and m["message_type"] != 2]
        return {"id": conversacion.numero, "status": conversacion.estado, "messages": visibles}
