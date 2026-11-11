"""src/infrastructure/fastapi/routes/actuadores_router.py."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.application.dtos.actuador_dto import (
    ActuadorCreateDTO,
    ActuadorResponseDTO,
    ActuadorUpdateDTO,
    ComandoActuadorDTO,
)
from src.application.use_cases.gestionar_actuadores import GestionarActuadoresUseCase
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.infrastructure.fastapi.actuadores_dependencies import (
    get_gestionar_actuadores_use_case,
)
from src.infrastructure.fastapi.dependencies import (
    get_usuario_actual,
)

router = APIRouter(prefix="/api/v1/actuadores", tags=["Actuadores IoT"])


@router.get(
    "",
    response_model=list[ActuadorResponseDTO],
    status_code=status.HTTP_200_OK,
    summary="Listar actuadores IoT asignados",
)
async def listar_actuadores(
    use_case: Annotated[
        GestionarActuadoresUseCase,
        Depends(get_gestionar_actuadores_use_case),
    ],
    planta_id: str | None = Query(None, description="Filtrar por ID de planta"),
    claims: Annotated[dict[str, Any] | None, Depends(get_usuario_actual)] = None,
) -> list[ActuadorResponseDTO]:
    """Lista todos los actuadores de la organización o de una planta específica."""
    org_id = (claims.get("org") if claims else None) or (claims.get("organizacion_id") if claims else None)
    return use_case.listar(planta_id=planta_id, organizacion_id=org_id)


@router.post(
    "",
    response_model=ActuadorResponseDTO,
    status_code=status.HTTP_201_CREATED,
    summary="Dar de alta y asignar un actuador IoT",
)
async def crear_actuador(
    dto: ActuadorCreateDTO,
    use_case: Annotated[
        GestionarActuadoresUseCase,
        Depends(get_gestionar_actuadores_use_case),
    ],
    claims: Annotated[dict[str, Any] | None, Depends(get_usuario_actual)] = None,
) -> ActuadorResponseDTO:
    """Registra y asigna un actuador (ej. Gralf Tuya) a una planta y alerta."""
    org_id = (
        (claims.get("org") if claims else None) or (claims.get("organizacion_id") if claims else None) or "org_default"
    )
    try:
        return use_case.crear(dto, organizacion_id=org_id)
    except PlantaNoEncontradaError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get(
    "/{actuador_id}",
    response_model=ActuadorResponseDTO,
    status_code=status.HTTP_200_OK,
    summary="Obtener detalle de un actuador IoT",
)
async def obtener_actuador(
    actuador_id: str,
    use_case: Annotated[
        GestionarActuadoresUseCase,
        Depends(get_gestionar_actuadores_use_case),
    ],
    claims: Annotated[dict[str, Any] | None, Depends(get_usuario_actual)] = None,
) -> ActuadorResponseDTO:
    actuador = use_case.obtener(actuador_id)
    if not actuador:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Actuador no encontrado")
    return actuador


@router.put(
    "/{actuador_id}",
    response_model=ActuadorResponseDTO,
    status_code=status.HTTP_200_OK,
    summary="Actualizar configuración de un actuador IoT",
)
async def actualizar_actuador(
    actuador_id: str,
    dto: ActuadorUpdateDTO,
    use_case: Annotated[
        GestionarActuadoresUseCase,
        Depends(get_gestionar_actuadores_use_case),
    ],
    claims: Annotated[dict[str, Any] | None, Depends(get_usuario_actual)] = None,
) -> ActuadorResponseDTO:
    try:
        return use_case.actualizar(actuador_id, dto)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e
    except PlantaNoEncontradaError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e


@router.delete(
    "/{actuador_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar un actuador IoT",
)
async def eliminar_actuador(
    actuador_id: str,
    use_case: Annotated[
        GestionarActuadoresUseCase,
        Depends(get_gestionar_actuadores_use_case),
    ],
    claims: Annotated[dict[str, Any] | None, Depends(get_usuario_actual)] = None,
) -> None:
    exito = use_case.eliminar(actuador_id)
    if not exito:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Actuador no encontrado")


@router.post(
    "/{actuador_id}/conmutar",
    status_code=status.HTTP_200_OK,
    summary="Comando manual de conmutación / prueba de actuador",
)
async def conmutar_actuador(
    actuador_id: str,
    comando: ComandoActuadorDTO,
    use_case: Annotated[
        GestionarActuadoresUseCase,
        Depends(get_gestionar_actuadores_use_case),
    ],
    claims: Annotated[dict[str, Any] | None, Depends(get_usuario_actual)] = None,
) -> dict[str, Any]:
    try:
        exito = await use_case.conmutar(actuador_id, comando)
        return {
            "exito": exito,
            "mensaje": f"Comando '{comando.accion}' ejecutado correctamente"
            if exito
            else "Fallo al enviar comando MQTT",
            "actuador_id": actuador_id,
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e
