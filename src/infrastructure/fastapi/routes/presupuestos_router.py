# src/infrastructure/fastapi/routes/presupuestos_router.py
"""Router para el motor de presupuesto y cotización comercial (D23)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from src.application.dtos.presupuesto_dtos import (
    PresupuestoCalculadoResponseDTO,
    PresupuestoObraRequestDTO,
)
from src.application.ports.repositorio_pricing_port import RepositorioPricingPort
from src.application.use_cases.calcular_presupuesto_obra import CalcularPresupuestoObraUseCase
from src.infrastructure.fastapi.service_token import verificar_service_token
from src.infrastructure.yaml.repositorio_pricing_yaml import RepositorioPricingYaml


def get_repositorio_pricing() -> RepositorioPricingPort:
    """Proveedor de dependencia para el repositorio de pricing."""
    return RepositorioPricingYaml()


def get_calcular_presupuesto_obra_use_case(
    repo: RepositorioPricingPort = Depends(get_repositorio_pricing),
) -> CalcularPresupuestoObraUseCase:
    """Proveedor de dependencia para el caso de uso CalcularPresupuestoObraUseCase."""
    return CalcularPresupuestoObraUseCase(repositorio_pricing=repo)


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
