"""src/infrastructure/asistencia/chatwoot.py — Bandeja API de Chatwoot para contestar los casos (#325).

Comprobado en el código de v4.21.0. El cliente escribe por la API pública de la bandeja; el asistente, con el token de
su Agent Bot. Ese token alcanza a toda la cuenta: por eso el número de conversación sale solo de `abrir`.
"""

import hashlib
import html
import logging
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx

from src.domain.asistencia.canal import (
    CanalAtencionPort,
    CanalCaidoError,
    ConversacionRemota,
    EstadoRemoto,
    MensajeRemoto,
    PedidoRechazadoError,
)
from src.domain.asistencia.value_objects import AutorMensaje

ESPERA_S = 5.0
SOLO_ARCHIVO = "DataMaq envió un archivo que todavía no se puede ver acá."
_ENTRANTE, _SALIENTE = 0, 1
_AUTORES_SALIENTES = {"user": AutorMensaje.DATAMAQ, "agent_bot": AutorMensaje.ASISTENTE}
_CAIDO = (401, 403, 408, 429)

# httpx registra cada URL en INFO, y la de la API pública lleva el identificador de la bandeja.
logging.getLogger("httpx").setLevel(logging.WARNING)


def texto_plano(contenido: str) -> str:
    """Chatwoot guarda Markdown y la app muestra texto tal cual."""
    texto = re.sub(r"<[^<>]+>", "", contenido)
    texto = re.sub(r"!?\[([^\]]*)\]\(([^)\s]+)[^)]*\)", lambda m: _enlace(m[1], m[2]), texto)
    texto = re.sub(r"(\*\*|__|~~|`+)(?=\S)(.+?)(?<=\S)\1", r"\2", texto, flags=re.S)
    texto = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", texto)
    texto = re.sub(r"^ {0,3}(#{1,6}|>)\s+", "", texto, flags=re.M)
    texto = re.sub(r"\\([\\`*_{}\[\]()#+\-.!>])", r"\1", texto)
    return html.unescape(texto).strip()


def _enlace(titulo: str, destino: str) -> str:
    return destino if titulo in ("", destino) else f"{titulo} ({destino})"


class CanalChatwoot(CanalAtencionPort):
    def __init__(
        self,
        url: str,
        bandeja: str,
        entorno: str,
        cuenta: str = "",
        token_asistente: str = "",
        transporte: httpx.BaseTransport | None = None,
    ) -> None:
        self._publica = f"/public/api/v1/inboxes/{quote(bandeja.strip(), safe='')}/contacts"
        self._privada = f"/api/v1/accounts/{quote(cuenta.strip(), safe='')}/conversations"
        self._entorno = entorno
        self._token = token_asistente.strip()
        self._con_asistente = bool(cuenta.strip() and self._token)
        self._http = httpx.Client(base_url=url.strip().rstrip("/"), timeout=ESPERA_S, transport=transporte)

    @property
    def tiene_asistente(self) -> bool:
        return self._con_asistente

    def cerrar(self) -> None:
        self._http.close()

    def abrir(self, conversacion_id: str, usuario_id: str) -> int:
        """El contacto no lleva planta, correo ni teléfono: lo ve cualquier agente de la cuenta."""
        identificador = f"{self._entorno}:usuario:{usuario_id}"
        corto = hashlib.sha256(identificador.encode()).hexdigest()[:4]
        contacto = {"source_id": conversacion_id, "identifier": identificador, "name": f"Cliente app {corto}"}
        self._pedir("POST", self._publica, contacto)
        return self._numero(self._pedir("POST", self._conversaciones(conversacion_id), {}))

    def leer(self, conversacion_id: str, numero: int) -> ConversacionRemota:
        datos = self._pedir("GET", f"{self._conversaciones(conversacion_id)}/{numero:d}")
        try:
            mensajes = tuple(_a_mensaje(m) for m in datos["messages"])
            return ConversacionRemota(EstadoRemoto(datos["status"]), tuple(sorted(mensajes, key=lambda m: m.id)))
        except (KeyError, TypeError, ValueError) as exc:
            raise PedidoRechazadoError("respuesta_inesperada") from exc

    def escribir_como_cliente(self, conversacion_id: str, numero: int, texto: str) -> int:
        ruta = f"{self._conversaciones(conversacion_id)}/{numero:d}/messages"
        return self._numero(self._pedir("POST", ruta, {"content": texto}))

    def escribir_como_asistente(self, numero: int, texto: str, privada: bool = False) -> int:
        cuerpo = {"content": texto, "message_type": "outgoing", "private": privada}
        return self._numero(self._pedir_como_asistente(f"{numero:d}/messages", cuerpo))

    def anotar_planta(self, numero: int, planta: str) -> None:
        self._pedir_como_asistente(f"{numero:d}/custom_attributes", {"custom_attributes": {"planta": planta}})

    def cambiar_estado(self, numero: int, estado: EstadoRemoto) -> None:
        self._pedir_como_asistente(f"{numero:d}/toggle_status", {"status": estado.value})

    def _conversaciones(self, conversacion_id: str) -> str:
        return f"{self._publica}/{quote(conversacion_id, safe='')}/conversations"

    def _pedir_como_asistente(self, ruta: str, cuerpo: Mapping[str, Any]) -> Any:
        if not self._con_asistente:
            raise PedidoRechazadoError("sin_asistente")
        return self._pedir("POST", f"{self._privada}/{ruta}", cuerpo, {"api_access_token": self._token})

    def _pedir(
        self,
        metodo: str,
        ruta: str,
        cuerpo: Mapping[str, Any] | None = None,
        cabeceras: Mapping[str, str] | None = None,
    ) -> Any:
        """Los errores llevan solo un código: la ruta tiene la credencial y el cuerpo, texto del cliente."""
        try:
            respuesta = self._http.request(metodo, ruta, json=cuerpo, headers=cabeceras)
        except httpx.HTTPError as exc:
            raise CanalCaidoError(type(exc).__name__) from None
        codigo = respuesta.status_code
        if codigo in _CAIDO or codigo >= 500:
            raise CanalCaidoError(f"http_{codigo}")
        if not respuesta.is_success:
            raise PedidoRechazadoError(f"http_{codigo}")
        try:
            return respuesta.json() if respuesta.content else {}
        except ValueError:
            raise PedidoRechazadoError("respuesta_inesperada") from None

    @staticmethod
    def _numero(datos: Any) -> int:
        numero = datos.get("id") if isinstance(datos, dict) else None
        if not isinstance(numero, int):
            raise PedidoRechazadoError("respuesta_inesperada")
        return numero


def _a_mensaje(datos: Mapping[str, Any]) -> MensajeRemoto:
    atributos = datos.get("content_attributes") or {}
    texto = texto_plano(datos.get("content") or "")
    if datos.get("attachments"):
        texto = f"{texto}\n{SOLO_ARCHIVO}".strip()
    autor = None
    if datos["message_type"] == _ENTRANTE:
        autor = AutorMensaje.CLIENTE
    elif datos["message_type"] == _SALIENTE and not atributos.get("automation_rule_id"):
        autor = _AUTORES_SALIENTES.get(str((datos.get("sender") or {}).get("type")))
    if autor is AutorMensaje.DATAMAQ and not texto:
        autor = None
    return MensajeRemoto(
        id=int(datos["id"]),
        autor=autor,
        texto=texto,
        creado_en=datetime.fromtimestamp(int(datos["created_at"]), timezone.utc),
        eliminado=bool(atributos.get("deleted")),
    )
