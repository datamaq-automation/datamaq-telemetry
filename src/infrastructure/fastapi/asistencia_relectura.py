"""src/infrastructure/fastapi/asistencia_relectura.py — Pide leer Chatwoot, sin esperar la respuesta (#325)."""

import time
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from src.application.use_cases.asistencia.gestionar_casos import ahora_utc
from src.infrastructure.asistencia.webhook_chatwoot import Novedad
from src.infrastructure.fastapi.asistencia_en_vivo import avisar_cambio
from src.infrastructure.fastapi.asistencia_loop import despertador
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.sqlalchemy.database import get_db_session
from src.infrastructure.sqlalchemy.repositories.asistencia_conversaciones_repository import (
    MySQLConversacionesAsistenciaRepository,
)
from src.infrastructure.sqlalchemy.repositories.asistencia_enlaces_repository import MySQLEnlacesAsistenciaRepository

# La app vuelve a pedir la conversación con cada aviso: sin esta pausa, cada respuesta costaría otra lectura.
PAUSA_S = 30.0
_MAXIMO = 1000


class PausaEntreAperturas:
    def __init__(self) -> None:
        self._ultima: dict[str, float] = {}

    def permite(self, conversacion_id: str) -> bool:
        ahora = time.monotonic()
        if ahora - self._ultima.get(conversacion_id, -PAUSA_S) < PAUSA_S:
            return False
        if len(self._ultima) >= _MAXIMO:
            self._ultima = {k: v for k, v in self._ultima.items() if ahora - v < PAUSA_S}
        self._ultima[conversacion_id] = ahora
        return True

    def olvidar(self) -> None:
        self._ultima.clear()


pausa_entre_aperturas = PausaEntreAperturas()


class Relectura:
    def __init__(
        self,
        db: Annotated[Session, Depends(get_db_session)],
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> None:
        self._db = db
        self._activa = settings.asistencia_responde and not settings.API_SOLO_LECTURA

    def al_abrir(self, conversacion_id: str) -> None:
        """Solo deja el pedido en la base: con Chatwoot caído, abrir la conversación tarda lo mismo."""
        if self._activa and pausa_entre_aperturas.permite(conversacion_id):
            MySQLEnlacesAsistenciaRepository(self._db).pedir_relectura(conversacion_id, ahora_utc())
            despertador.despertar()

    def al_abrir_caso(self, caso_id: str) -> None:
        conversacion_id = self._de_caso(caso_id) if self._activa else None
        if conversacion_id is not None:
            self.al_abrir(conversacion_id)

    def por_webhook(self, novedad: Novedad) -> None:
        enlaces = MySQLEnlacesAsistenciaRepository(self._db)
        enlace = enlaces.buscar_por_numero(novedad.numero) if self._activa else None
        if enlace is None:
            return
        visto = enlace.estado_visto.value if enlace.estado_visto else None
        if novedad.estado is None or novedad.estado != visto:  # si coincide, lo cambió este servidor
            enlaces.pedir_relectura(enlace.conversacion.id, ahora_utc())
            despertador.despertar()

    def avisar_caso(self, caso_id: str) -> None:
        conversacion_id = self._de_caso(caso_id)
        if conversacion_id is not None:
            avisar_cambio(self._db, conversacion_id)

    def enviar(self) -> None:
        """Hay un mensaje nuevo guardado: que salga ahora."""
        despertador.despertar()

    def _de_caso(self, caso_id: str) -> str | None:
        return MySQLConversacionesAsistenciaRepository(self._db).de_caso(caso_id)


ConRelectura = Annotated[Relectura, Depends(Relectura)]
