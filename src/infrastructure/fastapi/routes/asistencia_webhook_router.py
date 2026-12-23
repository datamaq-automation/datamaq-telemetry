"""src/infrastructure/fastapi/routes/asistencia_webhook_router.py — Chatwoot avisa que hay algo para leer (#325).

Sin sesión: lo autentica la firma. Solo pide la relectura y contesta. Si demorara o fallara, Chatwoot le marcaría el
mensaje como fallido a quien contestó.
"""

import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool

from src.infrastructure.asistencia.webhook_chatwoot import firma_valida, leer_novedad
from src.infrastructure.fastapi.asistencia_relectura import ConRelectura
from src.infrastructure.settings.config import Settings, get_settings

router = APIRouter(prefix="/api/v1/asistencia", tags=["Asistencia técnica"])

# Un mensaje de Chatwoot tiene hasta 150.000 caracteres, y el webhook lo trae dos veces.
TAMANIO_MAXIMO = 1024 * 1024


async def _leer_cuerpo(request: Request) -> bytes:
    """El tamaño se controla mientras llega: `Content-Length` puede faltar o mentir."""
    cuerpo = bytearray()
    async for parte in request.stream():
        cuerpo += parte
        if len(cuerpo) > TAMANIO_MAXIMO:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="cuerpo_demasiado_grande")
    return bytes(cuerpo)


@router.post("/webhooks/chatwoot", include_in_schema=False)
async def recibir_webhook(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    relectura: ConRelectura,
) -> dict[str, str]:
    if not settings.asistencia_responde:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    cuerpo = await _leer_cuerpo(request)
    firma, momento = (request.headers.get(f"x-chatwoot-{c}", "") for c in ("signature", "timestamp"))
    if not firma_valida(settings.ASISTENCIA_CHATWOOT_WEBHOOK_SECRET, cuerpo, firma, momento, time.time()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="firma_invalida")
    novedad = leer_novedad(cuerpo)
    if novedad is not None:
        await run_in_threadpool(relectura.por_webhook, novedad)
    return {"status": "ok"}
