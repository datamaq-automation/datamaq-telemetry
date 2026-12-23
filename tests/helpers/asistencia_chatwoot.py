"""tests/helpers/asistencia_chatwoot.py — Banco para probar la asistencia contra un Chatwoot simulado (#325)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from src.infrastructure.asistencia.chatwoot import CanalChatwoot
from src.infrastructure.fastapi.asistencia_relectura import pausa_entre_aperturas
from src.infrastructure.fastapi.dependencies_asistencia import crear_sincronizador, get_avisar_caso
from src.infrastructure.settings.config import get_settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.models_asistencia import (
    CasoAsistenciaModel,
    ConversacionAsistenciaModel,
    LecturaAsistenciaModel,
    MensajeAsistenciaModel,
)
from tests.fakes.chatwoot import BANDEJA, CUENTA, TOKEN, ChatwootFalso
from tests.helpers.asistencia import CASOS, Entorno

BASE = "/api/v1/asistencia"
CONVERSACIONES = f"{BASE}/conversaciones"
SECRETO = "secreto-del-webhook"
AJUSTES = {"URL": "https://x", "INBOX": BANDEJA, "CUENTA": CUENTA, "BOT_TOKEN": TOKEN, "WEBHOOK_SECRET": SECRETO}


class Banco:
    def __init__(self, entorno: Entorno) -> None:
        self.entorno, self.db = entorno, entorno.db
        self.chatwoot = ChatwootFalso()
        self.canal = self._canal(CUENTA, TOKEN)

    def _canal(self, cuenta: str, token: str) -> CanalChatwoot:
        return CanalChatwoot("https://crm.example/", BANDEJA, "app-dev", cuenta, token, self.chatwoot.transporte)

    def sin_asistente(self) -> None:
        self.canal = self._canal("", "")

    def vuelta(self, limite: int = 10) -> bool:
        """Una pasada del bucle, como si hubiera pasado la espera o hubiera llegado un webhook."""
        self.db.expire_all()
        ahora = datetime.now(timezone.utc) - timedelta(seconds=5)
        for fila in self.db.scalars(select(ConversacionAsistenciaModel)):
            if fila.proximo_intento_en is not None or fila.chatwoot_conversacion_id is not None:
                fila.proximo_intento_en = ahora
        self.db.commit()
        return self.pasada(limite)

    def pasada(self, limite: int = 10) -> bool:
        logger = get_logger("prueba")
        responde = crear_sincronizador(self.db, get_settings(), self.canal, logger).ejecutar(limite)
        self.db.expire_all()
        return responde

    @property
    def fila(self) -> ConversacionAsistenciaModel:
        self.db.expire_all()
        return self.db.scalars(select(ConversacionAsistenciaModel)).one()

    def minutos_hasta_la_proxima(self) -> float:
        assert self.fila.proximo_intento_en is not None
        return (self.fila.proximo_intento_en - datetime.now(timezone.utc)).total_seconds() / 60

    def abrir_caso(self) -> str:
        return self.entorno.abrir().json()["id"]

    def escribir(self, caso_id: str, texto: str = "Hola") -> None:
        cuerpo = {"texto": texto, "clave_envio": str(uuid4())}
        assert self.entorno.como("operador").post(f"{CASOS}/{caso_id}/mensajes", json=cuerpo).status_code == 201

    def caso(self, caso_id: str) -> dict[str, Any]:
        return self.entorno.como("operador").get(f"{CASOS}/{caso_id}").json()

    def charlar(self, valor: str = "motivo:sin_datos", conversacion_id: str | None = None) -> dict[str, Any]:
        ruta = f"{CONVERSACIONES}/{conversacion_id}/mensajes" if conversacion_id else CONVERSACIONES
        res = self.entorno.como("operador").post(ruta, json={"valor": valor, "clave_envio": str(uuid4())})
        assert res.status_code == 201, res.text
        return res.json()

    def textos_remotos(self) -> list[str]:
        return [m["content"] for m in self.chatwoot.unica.mensajes]


@contextmanager
def banco_asistencia(entorno: Entorno, monkeypatch: pytest.MonkeyPatch) -> Iterator[Banco]:
    for nombre, valor in AJUSTES.items():
        monkeypatch.setattr(get_settings(), f"ASISTENCIA_CHATWOOT_{nombre}", valor)
    entorno.app.dependency_overrides[get_avisar_caso] = lambda: lambda *_: None
    pausa_entre_aperturas.olvidar()
    yield Banco(entorno)
    for modelo in (CasoAsistenciaModel, ConversacionAsistenciaModel, LecturaAsistenciaModel, MensajeAsistenciaModel):
        entorno.db.execute(delete(modelo))
    entorno.db.commit()
