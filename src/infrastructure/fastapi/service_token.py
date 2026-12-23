# src/infrastructure/fastapi/service_token.py
"""Autenticación entre servicios por la cabecera X-Service-Token."""

from __future__ import annotations

import secrets

from fastapi import Depends, Header, HTTPException, status

from src.infrastructure.settings.config import Settings, get_settings


def verificar_service_token(
    x_service_token: str | None = Header(default=None, alias="X-Service-Token"),
    settings: Settings = Depends(get_settings),
) -> str:
    """Valida el token de servicio en tiempo constante (fail-closed si no está configurado)."""
    token_esperado = (settings.DATAMAQ_INTERNAL_SERVICE_TOKEN or "").strip()

    if not token_esperado or not x_service_token or not secrets.compare_digest(x_service_token, token_esperado):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de servicio inválido o ausente en cabecera X-Service-Token.",
        )
    return x_service_token
