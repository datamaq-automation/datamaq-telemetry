"""src/infrastructure/fastapi/routes/asistencia_mensajes_router.py — Conversación dentro de un caso (#325)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse

from src.application.dtos.asistencia_dto import (
    CasoDTO,
    EnviarMensajeRequestDTO,
    LimiteDeMensajesDTO,
    MarcarLeidoRequestDTO,
    SinLeerDTO,
)
from src.application.use_cases.asistencia.gestionar_casos import ConsultarCasosUseCase
from src.application.use_cases.asistencia.gestionar_mensajes import EnviarMensajeUseCase
from src.domain.asistencia.exceptions import DominioAsistenciaError, LimiteDeMensajesError
from src.infrastructure.fastapi.asistencia_comun import Actor, Vista, error_http, exigir_sesion_propia
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.dependencies_asistencia import (
    get_consultar_casos_use_case,
    get_enviar_mensaje_use_case,
)

router = APIRouter(prefix="/api/v1/asistencia", tags=["Asistencia técnica"])


@router.post(
    "/casos/{caso_id}/mensajes",
    response_model=CasoDTO,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(exigir_sesion_propia)],
    responses={
        200: {"model": CasoDTO, "description": "La `clave_envio` ya se había usado: el mensaje no se duplica"},
        429: {"model": LimiteDeMensajesDTO},
    },
)
def enviar_mensaje(
    caso_id: str,
    body: EnviarMensajeRequestDTO,
    actor: Actor,
    vista: Vista,
    use_case: Annotated[EnviarMensajeUseCase, Depends(get_enviar_mensaje_use_case)],
    response: Response,
) -> CasoDTO | JSONResponse:
    """Escribe en el caso. Si estaba resuelto, lo reabre. El superadmin contesta desde Chatwoot, no por acá."""
    if vista.es_superadmin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="forbidden")
    try:
        caso, es_nuevo = use_case.ejecutar(caso_id, body.texto, str(body.clave_envio), vista.plantas_visibles, actor)
    except LimiteDeMensajesError as exc:
        return JSONResponse(
            LimiteDeMensajesDTO(segundos=exc.segundos_restantes).model_dump(),
            status.HTTP_429_TOO_MANY_REQUESTS,
            {"Retry-After": str(exc.segundos_restantes)},
        )
    except DominioAsistenciaError as exc:
        raise error_http(exc) from exc
    if not es_nuevo:
        response.status_code = status.HTTP_200_OK
    return vista.detalle(caso)


@router.post(
    "/casos/{caso_id}/leido", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(exigir_sesion_propia)]
)
def marcar_leido(
    caso_id: str,
    body: MarcarLeidoRequestDTO,
    vista: Vista,
    casos: Annotated[ConsultarCasosUseCase, Depends(get_consultar_casos_use_case)],
) -> None:
    """Hasta qué mensaje leyó el usuario. Nunca retrocede. Para el superadmin no guarda nada."""
    try:
        casos.obtener(caso_id, vista.plantas_visibles)
    except DominioAsistenciaError as exc:
        raise error_http(exc) from exc
    if vista.lector is not None:
        vista.mensajes.marcar_leido(caso_id, vista.lector, int(body.hasta_mensaje_id))


@router.get("/sin-leer", response_model=SinLeerDTO, dependencies=[Depends(get_usuario_actual)])
def contar_sin_leer(vista: Vista) -> SinLeerDTO:
    return SinLeerDTO(casos=vista.mensajes.casos_sin_leer(vista.plantas_visibles or set(), vista.lector))
