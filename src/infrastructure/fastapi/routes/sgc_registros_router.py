"""src/infrastructure/fastapi/routes/sgc_registros_router.py — Registros FR-15 y FR-17 del SGC interno (#260)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from src.application.dtos.sgc_registros_dto import (
    ActorSgcDTO,
    CrearRegistroSgcRequestDTO,
    EditarRegistroSgcRequestDTO,
    FiltroRegistrosSgcDTO,
    NoLiberarRegistroSgcRequestDTO,
    PlantillaSgcResponseDTO,
    ReemplazarRegistroSgcRequestDTO,
    RegistroSgcResponseDTO,
)
from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.application.use_cases.gestionar_registros_sgc import GestionarRegistrosSgcUseCase
from src.domain.auth.rbac import POLITICA_REGISTROS_SGC, evaluar_acceso
from src.domain.sgc.exceptions import (
    DatosRegistroInvalidosError,
    DominioSgcException,
    RegistroIncompletoError,
    RegistroNoEncontradoError,
)
from src.domain.sgc.plantillas_registros import TipoRegistroSgc
from src.domain.telemetria.ports import RepositorioDispositivosPort
from src.infrastructure.fastapi.auditoria_superadmin import auditar_lectura_superadmin
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import (
    get_dispositivos_repository,
    get_usuario_actual,
    repo_organizaciones_resuelto,
    requiere_rol_superadmin,
)
from src.infrastructure.fastapi.dependencies_sgc import get_registros_sgc_use_case
from src.infrastructure.fastapi.ip_cliente import extraer_ip_cliente
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida

Claims = Annotated[dict[str, Any], Depends(get_usuario_actual)]
UseCase = Annotated[GestionarRegistrosSgcUseCase, Depends(get_registros_sgc_use_case)]


def _exigir_politica_registros(claims: Claims) -> None:
    """Superadmin con sesión propia: ni cliente OAuth ni PAT."""
    if not evaluar_acceso(claims, POLITICA_REGISTROS_SGC):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="permiso_insuficiente")


def _actor(claims: Claims, request: Request) -> ActorSgcDTO:
    usuario_id = str(claims.get("sub") or "") or None
    nombre = str(claims.get("email") or claims.get("usuario") or usuario_id or "sistema")
    return ActorSgcDTO(usuario_id=usuario_id, nombre=nombre, ip=extraer_ip_cliente(request))


Actor = Annotated[ActorSgcDTO, Depends(_actor)]


def _error_http(exc: DominioSgcException) -> HTTPException:
    if isinstance(exc, RegistroNoEncontradoError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="registro_no_encontrado")
    if isinstance(exc, (DatosRegistroInvalidosError, RegistroIncompletoError)):
        codigo = "registro_incompleto" if isinstance(exc, RegistroIncompletoError) else "datos_invalidos"
        problemas = [{"campo": p.campo, "etiqueta": p.etiqueta, "motivo": p.motivo} for p in exc.problemas]
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"codigo": codigo, "mensaje": str(exc), "problemas": problemas},
        )
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


def _auditar_lecturas(claims: dict[str, Any], request: Request, registros: list[RegistroSgcResponseDTO]) -> None:
    """Un evento por organización cuyos registros se leyeron, como en el resto de las lecturas del superadmin."""
    organizaciones: dict[str, list[str]] = {}
    for registro in registros:
        planta = repo_organizaciones_resuelto().obtener_planta_por_id(registro.planta_id)
        if planta and planta.organizacion_id:
            organizaciones.setdefault(planta.organizacion_id, []).append(registro.id)
    for organizacion_id, ids in organizaciones.items():
        recurso_id = ids[0] if len(ids) == 1 else None
        auditar_lectura_superadmin(
            claims, organizacion_id, "sgc_registro", recurso_id, request=request, detalle={"registros": ids}
        )


router = APIRouter(
    prefix="/api/v1/sgc/registros",
    tags=["SGC - Registros"],
    # `requiere_rol_superadmin` es el guard que lee la matriz de roles; la política suma el rechazo de los PAT.
    dependencies=[Depends(requiere_rol_superadmin), Depends(_exigir_politica_registros)],
)


@router.get("/plantillas/{tipo}", response_model=PlantillaSgcResponseDTO)
def obtener_plantilla_registro(tipo: TipoRegistroSgc, use_case: UseCase) -> PlantillaSgcResponseDTO:
    """Campos de la plantilla vigente, con su tipo y lo que se exige para liberar."""
    return use_case.plantilla(tipo)


@router.get("", response_model=list[RegistroSgcResponseDTO])
def listar_registros(
    filtro: Annotated[FiltroRegistrosSgcDTO, Query()], use_case: UseCase, claims: Claims, request: Request
) -> list[RegistroSgcResponseDTO]:
    registros = use_case.listar(filtro)
    _auditar_lecturas(claims, request, registros)
    return registros


@router.post("", response_model=RegistroSgcResponseDTO, status_code=status.HTTP_201_CREATED)
def crear_registro(
    body: CrearRegistroSgcRequestDTO,
    use_case: UseCase,
    claims: Claims,
    actor: Actor,
    request: Request,
    acceso_plantas: Annotated[GestionarAccesoPlantasUseCase, Depends(get_acceso_plantas_use_case)],
    dispositivos: Annotated[RepositorioDispositivosPort, Depends(get_dispositivos_repository)],
) -> RegistroSgcResponseDTO:
    planta_id = resolver_planta_permitida(claims, acceso_plantas, body.planta_id, request)
    dispositivo = dispositivos.obtener_por_id(body.dispositivo_id)
    if planta_id is None or dispositivo is None or dispositivo.planta_id != planta_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="dispositivo_no_encontrado")
    try:
        return use_case.crear(body.model_copy(update={"planta_id": planta_id}), actor)
    except DominioSgcException as exc:
        raise _error_http(exc) from exc


@router.get("/{registro_id}", response_model=RegistroSgcResponseDTO)
def obtener_registro(registro_id: str, use_case: UseCase, claims: Claims, request: Request) -> RegistroSgcResponseDTO:
    try:
        registro = use_case.obtener(registro_id)
    except DominioSgcException as exc:
        raise _error_http(exc) from exc
    _auditar_lecturas(claims, request, [registro])
    return registro


@router.patch("/{registro_id}", response_model=RegistroSgcResponseDTO)
def editar_registro(
    registro_id: str, body: EditarRegistroSgcRequestDTO, use_case: UseCase, actor: Actor
) -> RegistroSgcResponseDTO:
    try:
        return use_case.editar(registro_id, body.datos, actor)
    except DominioSgcException as exc:
        raise _error_http(exc) from exc


@router.post("/{registro_id}/liberar", response_model=RegistroSgcResponseDTO)
def liberar_registro(registro_id: str, use_case: UseCase, actor: Actor) -> RegistroSgcResponseDTO:
    try:
        return use_case.liberar(registro_id, actor)
    except DominioSgcException as exc:
        raise _error_http(exc) from exc


@router.post("/{registro_id}/no-liberar", response_model=RegistroSgcResponseDTO)
def no_liberar_registro(
    registro_id: str, body: NoLiberarRegistroSgcRequestDTO, use_case: UseCase, actor: Actor
) -> RegistroSgcResponseDTO:
    try:
        return use_case.no_liberar(registro_id, body.motivo, actor)
    except DominioSgcException as exc:
        raise _error_http(exc) from exc


@router.post("/{registro_id}/reemplazos", response_model=RegistroSgcResponseDTO, status_code=status.HTTP_201_CREATED)
def reemplazar_registro(
    registro_id: str, body: ReemplazarRegistroSgcRequestDTO, use_case: UseCase, actor: Actor
) -> RegistroSgcResponseDTO:
    """Crea un borrador que corrige a un registro cerrado, con sus mismos datos."""
    try:
        return use_case.reemplazar(registro_id, body.motivo, actor)
    except DominioSgcException as exc:
        raise _error_http(exc) from exc
