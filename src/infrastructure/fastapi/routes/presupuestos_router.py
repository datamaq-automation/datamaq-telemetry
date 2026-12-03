# src/infrastructure/fastapi/routes/presupuestos_router.py
"""Router para el motor de presupuesto y cotización comercial (D23)."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, status

from src.application.dtos.presupuesto_dtos import (
    PresupuestoCalculadoResponseDTO,
    PresupuestoObraRequestDTO,
)
from src.application.ports.repositorio_pricing_port import RepositorioPricingPort
from src.application.use_cases.calcular_presupuesto_obra import CalcularPresupuestoObraUseCase
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.yaml.repositorio_pricing_yaml import RepositorioPricingYaml


def get_repositorio_pricing() -> RepositorioPricingPort:
    """Proveedor de dependencia para el repositorio de pricing."""
    return RepositorioPricingYaml()


def get_calcular_presupuesto_obra_use_case(
    repo: RepositorioPricingPort = Depends(get_repositorio_pricing),
) -> CalcularPresupuestoObraUseCase:
    """Proveedor de dependencia para el caso de uso CalcularPresupuestoObraUseCase."""
    return CalcularPresupuestoObraUseCase(repositorio_pricing=repo)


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


router = APIRouter(
    prefix="/api/v1/presupuestos",
    tags=["Presupuestos"],
)


@router.post(
    "/obra",
    response_model=PresupuestoCalculadoResponseDTO,
    summary="Calcular presupuesto modular de obra e instalación en tablero (WBS)",
)
def calcular_presupuesto_obra(
    req: PresupuestoObraRequestDTO,
    _token: str = Depends(verificar_service_token),
    use_case: CalcularPresupuestoObraUseCase = Depends(get_calcular_presupuesto_obra_use_case),
) -> PresupuestoCalculadoResponseDTO:
    """Calcula el costo total de instalación, viáticos y mano de obra a partir del WBS y Código Postal."""
    return use_case.ejecutar(req)
