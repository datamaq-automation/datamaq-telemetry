"""src/infrastructure/fastapi/routes/sgc_router.py — Endpoints SGC ISO 9001:2015 (#337)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from src.application.dtos.audit_dto import RegistrarAuditLogDTO
from src.application.dtos.sgc_dto import (
    AvanzarEstadoSgcRequestDTO,
    CrearOrdenCambioSgcRequestDTO,
    CrearPuestaEnServicioRequestDTO,
    OrdenCambioSgcResponseDTO,
    PuestaEnServicioResponseDTO,
    RegistrarCalibracionTIRequestDTO,
    ResolverNoConformidadSgcRequestDTO,
    ValidarLecturaSgcRequestDTO,
)
from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.application.use_cases.gestionar_auditoria import RegistrarEventoAuditoriaUseCase
from src.application.use_cases.gestionar_puesta_en_servicio import GestionarPuestaEnServicioUseCase
from src.domain.auth.rbac import POLITICA_ESCRITURA, POLITICA_SUPERADMIN, evaluar_acceso
from src.domain.sgc.exceptions import DominioSgcException, HomologacionBloqueadaError, PuestaEnServicioInvalidaError
from src.domain.telemetria.ports import RepositorioDispositivosPort
from src.infrastructure.fastapi.auditoria_superadmin import auditar_lectura_superadmin
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import (
    get_dispositivos_repository,
    get_registrar_auditoria_use_case,
    get_usuario_actual,
    repo_organizaciones_resuelto,
)
from src.infrastructure.fastapi.dependencies_sgc import get_sgc_use_case
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.pdf.generador_acta_sgc import generar_pdf_acta_homologacion
from src.infrastructure.settings.config import get_settings


def _exigir_permiso_sgc(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if get_settings().AUTH_REQUIRED and not evaluar_acceso(claims, POLITICA_ESCRITURA):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="permiso_insuficiente")
    return claims


def _exigir_superadmin_sgc(claims: Annotated[dict[str, Any], Depends(get_usuario_actual)]) -> dict[str, Any]:
    if get_settings().AUTH_REQUIRED and not evaluar_acceso(claims, POLITICA_SUPERADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="permiso_insuficiente")
    return claims


def _exigir_acceso_puesta(
    puesta_id: str,
    request: Request,
    claims: Annotated[dict[str, Any], Depends(get_usuario_actual)],
    acceso_plantas: Annotated[GestionarAccesoPlantasUseCase, Depends(get_acceso_plantas_use_case)],
    use_case: Annotated[GestionarPuestaEnServicioUseCase, Depends(get_sgc_use_case)],
) -> None:
    """Misma regla de planta que listar y crear. Ajena e inexistente responden igual."""
    no_encontrada = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="puesta_no_encontrada")
    puesta = use_case.obtener(puesta_id)
    if puesta is None:
        raise no_encontrada
    if evaluar_acceso(claims, POLITICA_SUPERADMIN):
        planta = repo_organizaciones_resuelto().obtener_planta_por_id(puesta.planta_id)
        if planta and planta.organizacion_id:
            auditar_lectura_superadmin(
                claims,
                planta.organizacion_id,
                "puesta_en_servicio",
                puesta_id,
                request=request,
            )
        return
    try:
        resolver_planta_permitida(claims, acceso_plantas, puesta.planta_id, request=request)
    except HTTPException as exc:
        raise no_encontrada from exc


_ACCESO_PUESTA = [Depends(_exigir_acceso_puesta)]


def _exigir_dispositivo_de_planta(
    planta_id_resuelto: Annotated[str, Depends(resolver_planta_permitida)],
    body: CrearPuestaEnServicioRequestDTO,
    repo: Annotated[RepositorioDispositivosPort, Depends(get_dispositivos_repository)],
) -> None:
    dispositivo = repo.obtener_por_id(body.dispositivo_id)
    if dispositivo is None or dispositivo.planta_id != planta_id_resuelto:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="dispositivo_no_encontrado")


def _actor_desde_claims(claims: dict[str, Any]) -> str:
    return str(claims.get("email") or claims.get("sub") or "sistema")


def _traducir_error_sgc(exc: DominioSgcException) -> HTTPException:
    if isinstance(exc, HomologacionBloqueadaError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, PuestaEnServicioInvalidaError) and "no encontrada" in str(exc).lower():
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


router = APIRouter(
    prefix="/api/v1/sgc",
    tags=["SGC - ISO 9001:2015"],
    dependencies=[Depends(get_usuario_actual)],
)


@router.get("/plantas/{planta_id}/puestas", response_model=list[PuestaEnServicioResponseDTO])
def listar_puestas_en_servicio(
    planta_id_resuelto: Annotated[str, Depends(resolver_planta_permitida)],
    use_case: Annotated[GestionarPuestaEnServicioUseCase, Depends(get_sgc_use_case)],
) -> list[PuestaEnServicioResponseDTO]:
    return use_case.listar_por_planta(planta_id_resuelto)


@router.post(
    "/plantas/{planta_id}/puestas",
    response_model=PuestaEnServicioResponseDTO,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_exigir_permiso_sgc), Depends(_exigir_dispositivo_de_planta)],
)
def crear_puesta_en_servicio(
    planta_id_resuelto: Annotated[str, Depends(resolver_planta_permitida)],
    body: CrearPuestaEnServicioRequestDTO,
    claims: Annotated[dict[str, Any], Depends(_exigir_permiso_sgc)],
    use_case: Annotated[GestionarPuestaEnServicioUseCase, Depends(get_sgc_use_case)],
) -> PuestaEnServicioResponseDTO:
    _ = claims
    try:
        return use_case.crear(planta_id_resuelto, body)
    except DominioSgcException as exc:
        raise _traducir_error_sgc(exc) from exc


@router.get("/puestas/{puesta_id}", response_model=PuestaEnServicioResponseDTO, dependencies=_ACCESO_PUESTA)
def obtener_puesta_en_servicio(
    puesta_id: str,
    use_case: Annotated[GestionarPuestaEnServicioUseCase, Depends(get_sgc_use_case)],
) -> PuestaEnServicioResponseDTO:
    res = use_case.obtener(puesta_id)
    if res is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="puesta_no_encontrada")
    return res


@router.patch("/puestas/{puesta_id}/estado", response_model=PuestaEnServicioResponseDTO, dependencies=_ACCESO_PUESTA)
def avanzar_estado_puesta(
    puesta_id: str,
    body: AvanzarEstadoSgcRequestDTO,
    claims: Annotated[dict[str, Any], Depends(_exigir_permiso_sgc)],
    use_case: Annotated[GestionarPuestaEnServicioUseCase, Depends(get_sgc_use_case)],
) -> PuestaEnServicioResponseDTO:
    if body.estado_destino == "HOMOLOGADA":
        _exigir_superadmin_sgc(claims)
    try:
        return use_case.avanzar_estado(puesta_id, body, actor=_actor_desde_claims(claims))
    except DominioSgcException as exc:
        raise _traducir_error_sgc(exc) from exc


@router.post(
    "/puestas/{puesta_id}/calibracion-ti", response_model=PuestaEnServicioResponseDTO, dependencies=_ACCESO_PUESTA
)
def registrar_calibracion_ti_puesta(
    puesta_id: str,
    body: RegistrarCalibracionTIRequestDTO,
    claims: Annotated[dict[str, Any], Depends(_exigir_permiso_sgc)],
    use_case: Annotated[GestionarPuestaEnServicioUseCase, Depends(get_sgc_use_case)],
) -> PuestaEnServicioResponseDTO:
    try:
        return use_case.registrar_calibracion_ti(puesta_id, body, actor=_actor_desde_claims(claims))
    except DominioSgcException as exc:
        raise _traducir_error_sgc(exc) from exc


@router.post("/puestas/{puesta_id}/validar-metrologia", dependencies=_ACCESO_PUESTA)
def validar_metrologia_puesta(
    puesta_id: str,
    body: ValidarLecturaSgcRequestDTO,
    claims: Annotated[dict[str, Any], Depends(_exigir_permiso_sgc)],
    use_case: Annotated[GestionarPuestaEnServicioUseCase, Depends(get_sgc_use_case)],
) -> dict[str, Any]:
    _ = claims
    try:
        puesta_dto, reporte = use_case.validar_metrologia(puesta_id, body)
    except DominioSgcException as exc:
        raise _traducir_error_sgc(exc) from exc
    return {
        "puesta": puesta_dto.model_dump(),
        "conforme": reporte.conforme,
        "resumen_tecnico": reporte.resumen_tecnico,
        "diagnostico_general": reporte.diagnostico_fasorial.diagnostico_general,
        "secuencia_fases": reporte.diagnostico_fasorial.secuencia_fases,
    }


@router.post(
    "/puestas/{puesta_id}/no-conformidades/resolver",
    response_model=PuestaEnServicioResponseDTO,
    dependencies=_ACCESO_PUESTA,
)
def resolver_no_conformidad_puesta(
    puesta_id: str,
    body: ResolverNoConformidadSgcRequestDTO,
    claims: Annotated[dict[str, Any], Depends(_exigir_superadmin_sgc)],
    use_case: Annotated[GestionarPuestaEnServicioUseCase, Depends(get_sgc_use_case)],
    auditoria: Annotated[RegistrarEventoAuditoriaUseCase, Depends(get_registrar_auditoria_use_case)],
) -> PuestaEnServicioResponseDTO:
    try:
        resultado = use_case.resolver_no_conformidad(puesta_id, body)
    except DominioSgcException as exc:
        raise _traducir_error_sgc(exc) from exc
    auditoria.ejecutar(
        RegistrarAuditLogDTO(
            actor_usuario_id=str(claims.get("sub") or ""),
            actor_email=_actor_desde_claims(claims),
            accion="SGC_NC_RESUELTA",
            categoria="SGC",
            resultado="EXITO",
            recurso_tipo="sgc_puesta_en_servicio",
            recurso_id=puesta_id,
            metadatos={"codigo": body.codigo, "observacion": body.observacion},
        )
    )
    return resultado


@router.post(
    "/plantas/{planta_id}/ordenes-cambio",
    response_model=OrdenCambioSgcResponseDTO,
    status_code=status.HTTP_201_CREATED,
)
def crear_orden_cambio_sgc(
    planta_id_resuelto: Annotated[str, Depends(resolver_planta_permitida)],
    body: CrearOrdenCambioSgcRequestDTO,
    claims: Annotated[dict[str, Any], Depends(_exigir_superadmin_sgc)],
    use_case: Annotated[GestionarPuestaEnServicioUseCase, Depends(get_sgc_use_case)],
) -> OrdenCambioSgcResponseDTO:
    try:
        return use_case.crear_orden_cambio(planta_id_resuelto, body, actor=_actor_desde_claims(claims))
    except DominioSgcException as exc:
        raise _traducir_error_sgc(exc) from exc


@router.get("/puestas/{puesta_id}/acta", dependencies=_ACCESO_PUESTA)
def descargar_acta_homologacion(
    puesta_id: str,
    claims: Annotated[dict[str, Any], Depends(_exigir_superadmin_sgc)],
    use_case: Annotated[GestionarPuestaEnServicioUseCase, Depends(get_sgc_use_case)],
    formato: Annotated[Literal["json", "pdf"], Query()] = "json",
) -> Response:
    _ = claims
    try:
        acta = use_case.emitir_acta(puesta_id)
    except DominioSgcException as exc:
        raise _traducir_error_sgc(exc) from exc

    if formato == "pdf":
        pdf_bytes = generar_pdf_acta_homologacion(acta)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="acta_{puesta_id}.pdf"'},
        )
    return Response(content=acta.json_canonico, media_type="application/json")
