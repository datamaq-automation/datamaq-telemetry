"""src/infrastructure/fastapi/routes/asistencia_router.py — Asistencia técnica a clientes (#321)."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response, status

from src.application.dtos.asistencia_dto import (
    CambiarEstadoCasoRequestDTO,
    CasoDTO,
    CasoResumenDTO,
    CrearCasoRequestDTO,
    DiagnosticarRequestDTO,
    DiagnosticoDTO,
    FiltroCasosDTO,
)
from src.application.use_cases.asistencia.diagnosticar import DiagnosticarUseCase
from src.application.use_cases.asistencia.gestionar_casos import (
    CambiarEstadoCasoUseCase,
    ConsultarCasosUseCase,
    CrearCasoUseCase,
)
from src.domain.asistencia.entities import PedidoCaso
from src.domain.asistencia.exceptions import (
    DominioAsistenciaError,
)
from src.domain.asistencia.value_objects import MotivoAsistencia
from src.infrastructure.fastapi.asistencia_comun import (
    AccesoPlantas,
    Actor,
    Claims,
    Vista,
    error_http,
    exigir_sesion_propia,
)
from src.infrastructure.fastapi.asistencia_relectura import ConRelectura
from src.infrastructure.fastapi.dependencies import get_usuario_actual, requiere_rol_superadmin
from src.infrastructure.fastapi.dependencies_asistencia import (
    get_avisar_caso,
    get_cambiar_estado_caso_use_case,
    get_consultar_casos_use_case,
    get_crear_caso_use_case,
    get_diagnosticar_use_case,
)
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida

Consultar = Annotated[ConsultarCasosUseCase, Depends(get_consultar_casos_use_case)]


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
    except DominioAsistenciaError as exc:
        raise error_http(exc) from exc
    return DiagnosticoDTO.model_validate(diagnostico)


@router.post(
    "/casos",
    response_model=CasoDTO,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(exigir_sesion_propia)],
    responses={200: {"model": CasoDTO, "description": "La `clave_envio` ya se había usado: devuelve el mismo caso"}},
)
def crear_caso(
    body: CrearCasoRequestDTO,
    claims: Claims,
    actor: Actor,
    acceso_plantas: AccesoPlantas,
    vista: Vista,
    use_case: Annotated[CrearCasoUseCase, Depends(get_crear_caso_use_case)],
    avisar: Annotated[Callable[[str, str, MotivoAsistencia], None], Depends(get_avisar_caso)],
    tareas: BackgroundTasks,
    request: Request,
    response: Response,
    relectura: ConRelectura,
) -> CasoDTO:
    """Guarda el caso con el diagnóstico de este momento. El aviso por correo sale después de responder."""
    resolver_planta_permitida(claims, acceso_plantas, body.planta_id, request)
    pedido = PedidoCaso(
        planta_id=body.planta_id,
        motivo=body.motivo,
        descripcion=body.descripcion,
        usuario_id=actor.usuario_id,
        clave_envio=str(body.clave_envio),
        dispositivo_id=body.dispositivo_id,
    )
    try:
        caso, es_nuevo = use_case.ejecutar(pedido, actor)
    except DominioAsistenciaError as exc:
        raise error_http(exc) from exc
    if es_nuevo:
        tareas.add_task(avisar, caso.id, vista.nombre_planta(body.planta_id), body.motivo)
    else:
        response.status_code = status.HTTP_200_OK
    relectura.enviar()
    return vista.detalle(caso)


@router.get("/casos", response_model=list[CasoResumenDTO])
def listar_casos(
    filtro: Annotated[FiltroCasosDTO, Query()],
    claims: Claims,
    acceso_plantas: AccesoPlantas,
    vista: Vista,
    use_case: Consultar,
    request: Request,
) -> list[CasoResumenDTO]:
    """Casos de las plantas que ve el usuario, del más nuevo al más viejo."""
    visibles = vista.plantas_visibles
    if filtro.planta_id is not None:
        resolver_planta_permitida(claims, acceso_plantas, filtro.planta_id, request)
        visibles = {filtro.planta_id}
    casos = use_case.listar(visibles, filtro.estado, filtro.limite)
    vista.auditar_lectura(casos)
    return vista.resumenes(casos)


@router.get("/casos/{caso_id}", response_model=CasoDTO, dependencies=[Depends(get_usuario_actual)])
def obtener_caso(caso_id: str, vista: Vista, use_case: Consultar, relectura: ConRelectura) -> CasoDTO:
    try:
        caso = use_case.obtener(caso_id, vista.plantas_visibles)
    except DominioAsistenciaError as exc:
        raise error_http(exc) from exc
    vista.auditar_lectura([caso])
    relectura.al_abrir_caso(caso_id)
    return vista.detalle(caso)


@router.patch("/casos/{caso_id}", response_model=CasoDTO, dependencies=[Depends(requiere_rol_superadmin)])
def cambiar_estado_caso(
    caso_id: str,
    body: CambiarEstadoCasoRequestDTO,
    actor: Actor,
    vista: Vista,
    use_case: Annotated[CambiarEstadoCasoUseCase, Depends(get_cambiar_estado_caso_use_case)],
    relectura: ConRelectura,
) -> CasoDTO:
    try:
        caso = use_case.ejecutar(caso_id, body.estado, actor)
    except DominioAsistenciaError as exc:
        raise error_http(exc) from exc
    relectura.avisar_caso(caso_id)
    return vista.detalle(caso)
