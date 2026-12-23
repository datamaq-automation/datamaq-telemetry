"""src/infrastructure/fastapi/routes/asistencia_router.py — Asistencia técnica a clientes (#321)."""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status

from src.application.dtos.asistencia_dto import (
    CambiarEstadoCasoRequestDTO,
    CasoDTO,
    CasoResumenDTO,
    CrearCasoRequestDTO,
    DiagnosticarRequestDTO,
    DiagnosticoDTO,
    FiltroCasosDTO,
)
from src.application.dtos.auth_dto import PlantaAccesoDTO
from src.application.use_cases.asistencia.diagnosticar import DiagnosticarUseCase
from src.application.use_cases.asistencia.gestionar_casos import (
    ActorAsistencia,
    CambiarEstadoCasoUseCase,
    ConsultarCasosUseCase,
    CrearCasoUseCase,
)
from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.asistencia.entities import CasoAsistencia, PedidoCaso
from src.domain.asistencia.exceptions import (
    CasoNoEncontradoError,
    ClaveEnvioReutilizadaError,
    DominioAsistenciaError,
    EquipoNoEncontradoError,
    LimiteDeCasosError,
)
from src.domain.asistencia.value_objects import MotivoAsistencia
from src.domain.auth.ports import RepositorioUsuariosPort
from src.domain.auth.rbac import POLITICA_SESION_PROPIA, evaluar_acceso
from src.infrastructure.fastapi.auditoria_superadmin import auditar_lectura_superadmin
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case, get_usuarios_repository
from src.infrastructure.fastapi.dependencies import get_usuario_actual, requiere_rol_superadmin
from src.infrastructure.fastapi.dependencies_asistencia import (
    get_avisar_caso,
    get_cambiar_estado_caso_use_case,
    get_consultar_casos_use_case,
    get_crear_caso_use_case,
    get_diagnosticar_use_case,
)
from src.infrastructure.fastapi.ip_cliente import extraer_ip_cliente
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida

Claims = Annotated[dict[str, Any], Depends(get_usuario_actual)]
AccesoPlantas = Annotated[GestionarAccesoPlantasUseCase, Depends(get_acceso_plantas_use_case)]
Consultar = Annotated[ConsultarCasosUseCase, Depends(get_consultar_casos_use_case)]
Usuarios = Annotated[RepositorioUsuariosPort, Depends(get_usuarios_repository)]

router = APIRouter(prefix="/api/v1/asistencia", tags=["Asistencia técnica"])


def _exigir_sesion_propia(claims: Claims) -> None:
    if not evaluar_acceso(claims, POLITICA_SESION_PROPIA):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="forbidden")


def _actor(claims: Claims, request: Request) -> ActorAsistencia:
    email = claims.get("email") or claims.get("usuario")
    return ActorAsistencia(str(claims.get("sub") or ""), str(email) if email else None, extraer_ip_cliente(request))


Actor = Annotated[ActorAsistencia, Depends(_actor)]


def _plantas_visibles(claims: Claims, acceso_plantas: AccesoPlantas) -> dict[str, PlantaAccesoDTO]:
    usuario_id, rol = str(claims.get("sub") or "") or None, str(claims.get("rol") or "")
    return {p.id: p for p in acceso_plantas.resolver(usuario_id, rol, claims.get("org"))}


Plantas = Annotated[dict[str, PlantaAccesoDTO], Depends(_plantas_visibles)]


def _error_http(exc: DominioAsistenciaError) -> HTTPException:
    if isinstance(exc, EquipoNoEncontradoError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail="dispositivo_no_encontrado")
    if isinstance(exc, CasoNoEncontradoError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail="caso_no_encontrado")
    if isinstance(exc, ClaveEnvioReutilizadaError):
        return HTTPException(status.HTTP_409_CONFLICT, detail="clave_envio_reutilizada")
    if isinstance(exc, LimiteDeCasosError):
        espera = {"Retry-After": str(exc.segundos_restantes)}
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail="limite_de_casos", headers=espera)
    raise exc


def _nombre_planta(plantas: dict[str, PlantaAccesoDTO], planta_id: str) -> str:
    return plantas[planta_id].nombre if planta_id in plantas else planta_id


def _filtro_plantas(claims: dict[str, Any], plantas: dict[str, PlantaAccesoDTO]) -> set[str] | None:
    """`None` para el superadmin: también ve los casos de una planta que ya no está cargada."""
    return None if claims.get("rol") == "superadmin" else set(plantas)


def _a_dto(
    caso: CasoAsistencia, claims: dict[str, Any], plantas: dict[str, PlantaAccesoDTO], usuarios: RepositorioUsuariosPort
) -> CasoDTO:
    resumen = CasoResumenDTO.desde_caso(
        caso, _nombre_planta(plantas, caso.pedido.planta_id), str(claims.get("sub") or "")
    )
    autor = usuarios.obtener_por_id(caso.pedido.usuario_id) if claims.get("rol") == "superadmin" else None
    return CasoDTO(
        **resumen.model_dump(),
        descripcion=caso.pedido.descripcion,
        diagnostico=DiagnosticoDTO.model_validate(caso.diagnostico),
        creado_por=autor.usuario if autor else None,
    )


def _auditar_lectura(
    claims: dict[str, Any], request: Request, casos: list[CasoAsistencia], plantas: dict[str, PlantaAccesoDTO]
) -> None:
    """Un evento por organización cuyos casos leyó un superadmin."""
    por_organizacion: dict[str, list[str]] = {}
    for caso in casos:
        planta = plantas.get(caso.pedido.planta_id)
        if planta and planta.organizacion_id:
            por_organizacion.setdefault(planta.organizacion_id, []).append(caso.id)
    for organizacion_id, ids in por_organizacion.items():
        recurso_id = ids[0] if len(ids) == 1 else None
        auditar_lectura_superadmin(
            claims, organizacion_id, "asistencia_caso", recurso_id, request=request, detalle={"casos": ids}
        )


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
        raise _error_http(exc) from exc
    return DiagnosticoDTO.model_validate(diagnostico)


@router.post(
    "/casos",
    response_model=CasoDTO,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_exigir_sesion_propia)],
    responses={200: {"model": CasoDTO, "description": "La `clave_envio` ya se había usado: devuelve el mismo caso"}},
)
def crear_caso(
    body: CrearCasoRequestDTO,
    claims: Claims,
    actor: Actor,
    acceso_plantas: AccesoPlantas,
    plantas: Plantas,
    use_case: Annotated[CrearCasoUseCase, Depends(get_crear_caso_use_case)],
    avisar: Annotated[Callable[[str, str, MotivoAsistencia], None], Depends(get_avisar_caso)],
    usuarios: Usuarios,
    tareas: BackgroundTasks,
    request: Request,
    response: Response,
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
        raise _error_http(exc) from exc
    if es_nuevo:
        tareas.add_task(avisar, caso.id, _nombre_planta(plantas, body.planta_id), body.motivo)
    else:
        response.status_code = status.HTTP_200_OK
    return _a_dto(caso, claims, plantas, usuarios)


@router.get("/casos", response_model=list[CasoResumenDTO])
def listar_casos(
    filtro: Annotated[FiltroCasosDTO, Query()],
    claims: Claims,
    acceso_plantas: AccesoPlantas,
    plantas: Plantas,
    use_case: Consultar,
    request: Request,
) -> list[CasoResumenDTO]:
    """Casos de las plantas que ve el usuario, del más nuevo al más viejo."""
    visibles = _filtro_plantas(claims, plantas)
    if filtro.planta_id is not None:
        resolver_planta_permitida(claims, acceso_plantas, filtro.planta_id, request)
        visibles = {filtro.planta_id}
    casos = use_case.listar(visibles, filtro.estado, filtro.limite)
    _auditar_lectura(claims, request, casos, plantas)
    usuario_id = str(claims.get("sub") or "")
    return [CasoResumenDTO.desde_caso(c, _nombre_planta(plantas, c.pedido.planta_id), usuario_id) for c in casos]


@router.get("/casos/{caso_id}", response_model=CasoDTO)
def obtener_caso(
    caso_id: str, claims: Claims, plantas: Plantas, use_case: Consultar, usuarios: Usuarios, request: Request
) -> CasoDTO:
    try:
        caso = use_case.obtener(caso_id, _filtro_plantas(claims, plantas))
    except DominioAsistenciaError as exc:
        raise _error_http(exc) from exc
    _auditar_lectura(claims, request, [caso], plantas)
    return _a_dto(caso, claims, plantas, usuarios)


@router.patch("/casos/{caso_id}", response_model=CasoDTO)
def cambiar_estado_caso(
    caso_id: str,
    body: CambiarEstadoCasoRequestDTO,
    claims: Annotated[dict[str, Any], Depends(requiere_rol_superadmin)],
    actor: Actor,
    plantas: Plantas,
    use_case: Annotated[CambiarEstadoCasoUseCase, Depends(get_cambiar_estado_caso_use_case)],
    usuarios: Usuarios,
) -> CasoDTO:
    try:
        caso = use_case.ejecutar(caso_id, body.estado, actor)
    except DominioAsistenciaError as exc:
        raise _error_http(exc) from exc
    return _a_dto(caso, claims, plantas, usuarios)
