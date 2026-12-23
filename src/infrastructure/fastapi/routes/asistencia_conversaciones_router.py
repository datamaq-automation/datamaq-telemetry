"""src/infrastructure/fastapi/routes/asistencia_conversaciones_router.py — Panel con asistente automático (#325)."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse

from src.application.dtos.asistencia_dto import (
    ConversacionDTO,
    ConversarRequestDTO,
    EmpezarConversacionRequestDTO,
    InicioAsistenciaDTO,
    LimiteDeMensajesDTO,
    MarcarLeidoRequestDTO,
    OpcionDTO,
)
from src.application.use_cases.asistencia.conversar import (
    ContextoPantalla,
    ConversarUseCase,
    Entrada,
    ResultadoTurno,
)
from src.application.use_cases.asistencia.gestionar_casos import ConsultarCasosUseCase
from src.domain.asistencia.conversacion import Conversacion
from src.domain.asistencia.exceptions import (
    CasoNoEncontradoError,
    ConversacionNoEncontradaError,
    DominioAsistenciaError,
    LimiteDeMensajesError,
)
from src.domain.asistencia.guion import EstadoGuion
from src.domain.asistencia.value_objects import MotivoAsistencia
from src.infrastructure.fastapi.asistencia_comun import (
    Actor,
    Vista,
    error_http,
    exigir_sesion_propia,
    respuesta_por_limite,
)
from src.infrastructure.fastapi.asistencia_relectura import ConRelectura
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.dependencies_asistencia import (
    get_avisar_caso,
    get_consultar_casos_use_case,
    get_conversar_use_case,
)

router = APIRouter(prefix="/api/v1/asistencia", tags=["Asistencia técnica"])

Conversar = Annotated[ConversarUseCase, Depends(get_conversar_use_case)]


def _solo_clientes(vista: Vista) -> None:
    if vista.es_superadmin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="forbidden")


def _entrada(body: ConversarRequestDTO) -> Entrada:
    return Entrada(clave_envio=str(body.clave_envio), texto=body.texto, valor=body.valor)


class _Turnos:
    """Contesta y, si el turno creó un caso, deja el aviso por correo para después de responder."""

    def __init__(
        self,
        vista: Vista,
        avisar: Annotated[Callable[[str, str, MotivoAsistencia], None], Depends(get_avisar_caso)],
        tareas: BackgroundTasks,
        response: Response,
        relectura: ConRelectura,
    ) -> None:
        self._vista = vista
        self._avisar = avisar
        self._tareas = tareas
        self._response = response
        self._relectura = relectura

    def responder(self, turno: Callable[[], ResultadoTurno]) -> ConversacionDTO | JSONResponse:
        try:
            resultado = turno()
        except LimiteDeMensajesError as exc:
            return respuesta_por_limite(exc)
        except CasoNoEncontradoError as exc:
            raise error_http(ConversacionNoEncontradaError()) from exc  # perdió el acceso a la planta
        except DominioAsistenciaError as exc:
            raise error_http(exc) from exc
        if not resultado.es_nuevo:
            self._response.status_code = status.HTTP_200_OK
        caso = resultado.caso_creado
        if caso is not None:
            planta = self._vista.nombre_planta(caso.pedido.planta_id)
            self._tareas.add_task(self._avisar, caso.id, planta, caso.pedido.motivo)
        self._relectura.enviar()
        return self._vista.conversacion(resultado.conversacion)


Turnos = Annotated[_Turnos, Depends(_Turnos)]

_RESPUESTAS: dict[int | str, dict[str, object]] = {
    200: {"model": ConversacionDTO, "description": "La `clave_envio` ya se había usado, o la opción llegó tarde"},
    429: {"model": LimiteDeMensajesDTO},
}


@router.get("/inicio", response_model=InicioAsistenciaDTO, dependencies=[Depends(get_usuario_actual)])
def iniciar_panel(vista: Vista, use_case: Conversar, relectura: ConRelectura) -> InicioAsistenciaDTO:
    """Saludo y primeras opciones. No guarda nada: la conversación nace con el primer mensaje."""
    if not (use_case.encendido and vista.puede_escribir and vista.nombres_plantas):
        return InicioAsistenciaDTO(disponible=False)
    menu, pendiente = EstadoGuion(), use_case.sin_terminar(vista.usuario_id)
    if pendiente is not None:
        relectura.al_abrir(pendiente.id)
    return InicioAsistenciaDTO(
        disponible=True,
        texto=menu.pregunta,
        opciones=[OpcionDTO.model_validate(o) for o in menu.opciones],
        conversacion=vista.conversacion(pendiente) if pendiente else None,
    )


@router.post(
    "/conversaciones",
    response_model=ConversacionDTO,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(exigir_sesion_propia), Depends(_solo_clientes)],
    responses=_RESPUESTAS,
)
def empezar_conversacion(
    body: EmpezarConversacionRequestDTO, actor: Actor, vista: Vista, use_case: Conversar, turnos: Turnos
) -> ConversacionDTO | JSONResponse:
    """Primer mensaje. Si el usuario ya tenía una conversación sin terminar, sigue en esa."""
    contexto = ContextoPantalla(body.contexto.planta_id, body.contexto.dispositivo_id)
    return turnos.responder(lambda: use_case.empezar(_entrada(body), contexto, vista.nombres_plantas, actor))


@router.post(
    "/conversaciones/{conversacion_id}/mensajes",
    response_model=ConversacionDTO,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(exigir_sesion_propia), Depends(_solo_clientes)],
    responses=_RESPUESTAS,
)
def seguir_conversacion(
    conversacion_id: str, body: ConversarRequestDTO, actor: Actor, vista: Vista, use_case: Conversar, turnos: Turnos
) -> ConversacionDTO | JSONResponse:
    """El asistente contesta en la misma respuesta. Si ya atiende una persona, el mensaje queda para ella."""
    return turnos.responder(lambda: use_case.continuar(conversacion_id, _entrada(body), vista.nombres_plantas, actor))


def _propia(
    conversacion_id: str,
    vista: Vista,
    use_case: Conversar,
    casos: Annotated[ConsultarCasosUseCase, Depends(get_consultar_casos_use_case)],
) -> Conversacion:
    try:
        conversacion = use_case.obtener(conversacion_id, vista.usuario_id)
        if conversacion.caso_id is not None:
            casos.obtener(conversacion.caso_id, vista.plantas_visibles)
    except DominioAsistenciaError as exc:
        raise error_http(ConversacionNoEncontradaError()) from exc
    return conversacion


Propia = Annotated[Conversacion, Depends(_propia)]


@router.get(
    "/conversaciones/{conversacion_id}", response_model=ConversacionDTO, dependencies=[Depends(get_usuario_actual)]
)
def obtener_conversacion(conversacion: Propia, vista: Vista, relectura: ConRelectura) -> ConversacionDTO:
    """Solo para su autor. Con caso, además tiene que ver la planta."""
    relectura.al_abrir(conversacion.id)
    return vista.conversacion(conversacion)


@router.post(
    "/conversaciones/{conversacion_id}/leido",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(exigir_sesion_propia), Depends(_solo_clientes)],
)
def marcar_conversacion_leida(conversacion: Propia, body: MarcarLeidoRequestDTO, vista: Vista) -> None:
    """Para una conversación que contestó una persona antes de haber caso."""
    vista.mensajes.marcar_conversacion_leida(conversacion.id, vista.usuario_id, int(body.hasta_mensaje_id))
