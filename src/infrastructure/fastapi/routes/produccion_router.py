"""src/infrastructure/fastapi/routes/produccion_router.py — Endpoints para sensórica de proceso y SEC híbrido."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status

from src.adapters.gateways.in_memory_variables_proceso_repository import (
    InMemoryVariablesProcesoRepository,
)
from src.application.dtos.produccion_dto import (
    LecturaProcesoRequestDTO,
    LecturaProcesoResponseDTO,
)
from src.application.dtos.resumen_produccion_dto import ResumenProduccionResponseDTO
from src.application.mappers.produccion_mapper import lectura_to_dto
from src.application.use_cases.consultar_resumen_produccion import ConsultarResumenProduccionUseCase
from src.application.use_cases.registrar_lectura_proceso import RegistrarLecturaProcesoUseCase
from src.domain.produccion.ports import RepositorioVariablesProcesoPort
from src.infrastructure.fastapi.dependencies import get_usuario_actual, requiere_rol_escritura
from src.infrastructure.fastapi.dependencies_produccion import get_resumen_produccion_use_case
from src.infrastructure.fastapi.device_ownership import verificar_maquina_de_lectura, verificar_propiedad_maquina
from src.infrastructure.fastapi.error_handler import manejar_error_http

_repo_proceso_singleton: RepositorioVariablesProcesoPort = InMemoryVariablesProcesoRepository()


def get_variables_proceso_repository() -> RepositorioVariablesProcesoPort:
    return _repo_proceso_singleton


def get_registrar_lectura_use_case(
    repo: Annotated[RepositorioVariablesProcesoPort, Depends(get_variables_proceso_repository)],
) -> RegistrarLecturaProcesoUseCase:
    return RegistrarLecturaProcesoUseCase(repo_proceso=repo)


router = APIRouter(
    prefix="/api/v1/produccion",
    tags=["Producción & EnPI"],
    dependencies=[Depends(get_usuario_actual)],
)


@router.get(
    "/maquinas/{maquina_id}/resumen",
    response_model=ResumenProduccionResponseDTO,
    summary="Producción de una máquina: total del contador y lo producido hoy",
    dependencies=[Depends(verificar_propiedad_maquina)],
)
def obtener_resumen_produccion(
    maquina_id: str,
    use_case: Annotated[ConsultarResumenProduccionUseCase, Depends(get_resumen_produccion_use_case)],
) -> ResumenProduccionResponseDTO:
    """`unidades` en null significa que no se sabe; 0, que hubo con qué comparar y no se produjo."""
    try:
        return use_case.ejecutar(maquina_id)
    except Exception as exc:
        manejar_error_http(exc)


@router.post(
    "/lecturas",
    response_model=LecturaProcesoResponseDTO,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
    summary="Ingestar lectura de sensórica de proceso (sensor inductivo de corte o metros)",
    dependencies=[Depends(requiere_rol_escritura), Depends(verificar_maquina_de_lectura)],
)
def registrar_lectura(
    dto: LecturaProcesoRequestDTO,
    use_case: Annotated[
        RegistrarLecturaProcesoUseCase,
        Depends(get_registrar_lectura_use_case),
    ],
    claims: Annotated[dict[str, Any], Depends(get_usuario_actual)],
    repo: Annotated[
        RepositorioVariablesProcesoPort,
        Depends(get_variables_proceso_repository),
    ],
) -> LecturaProcesoResponseDTO:
    """Registra una lectura discreta o acumulada de un sensor de proceso industrial."""
    if repo.obtener_configuracion(dto.maquina_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="maquina_no_encontrada")
    try:
        lectura = use_case.ejecutar(
            maquina_id=dto.maquina_id,
            momento=dto.momento,
            variable_tipo=dto.variable_tipo,
            delta_valor=dto.delta_valor,
            valor_acumulado=dto.valor_acumulado,
        )
        return lectura_to_dto(lectura, maquina_id=dto.maquina_id)
    except Exception as exc:
        manejar_error_http(exc)
