"""src/infrastructure/fastapi/routes/asistencia_router.py — Asistencia técnica a clientes (#321)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from src.application.dtos.asistencia_dto import DiagnosticarRequestDTO, DiagnosticoDTO
from src.application.use_cases.asistencia.diagnosticar import DiagnosticarUseCase
from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.asistencia.exceptions import EquipoNoEncontradoError
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.dependencies_asistencia import get_diagnosticar_use_case
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida

Claims = Annotated[dict[str, Any], Depends(get_usuario_actual)]
AccesoPlantas = Annotated[GestionarAccesoPlantasUseCase, Depends(get_acceso_plantas_use_case)]

router = APIRouter(prefix="/api/v1/asistencia", tags=["Asistencia técnica"])


@router.post("/diagnosticos", response_model=DiagnosticoDTO)
def diagnosticar(
    body: DiagnosticarRequestDTO,
    claims: Claims,
    acceso_plantas: AccesoPlantas,
    use_case: Annotated[DiagnosticarUseCase, Depends(get_diagnosticar_use_case)],
    request: Request,
) -> DiagnosticoDTO:
    """Revisa los equipos de la planta según el motivo. No guarda nada."""
    # El control va antes de leer: planta ajena, sin asignar e inexistente dan el mismo 404.
    resolver_planta_permitida(claims, acceso_plantas, body.planta_id, request)
    try:
        diagnostico = use_case.ejecutar(body.planta_id, body.motivo, body.dispositivo_id)
    except EquipoNoEncontradoError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="dispositivo_no_encontrado") from exc
    return DiagnosticoDTO.model_validate(diagnostico)
