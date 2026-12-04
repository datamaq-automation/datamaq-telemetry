"""src/infrastructure/fastapi/routes/disponibilidad_router.py."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from src.application.dtos.disponibilidad_dto import (
    CorregirClasificacionRequestDTO,
    EventoDisponibilidadResponseDTO,
    MetricasDisponibilidadOEEResponseDTO,
    ParadaProgramadaCreateDTO,
    ParadaProgramadaResponseDTO,
)
from src.application.dtos.intervalos_nilm_dto import ContratoIntervalosNilmDTO
from src.application.dtos.maquina_dto import (
    HistogramaPotenciaResponseDTO,
    MaquinaCreateDTO,
    MaquinaResponseDTO,
    MaquinaUpdateDTO,
)
from src.application.use_cases.exportar_disponibilidad import (
    ExportarDisponibilidadUseCase,
)
from src.application.use_cases.gestionar_disponibilidad import GestionarDisponibilidadUseCase
from src.application.use_cases.gestionar_maquinas import GestionarMaquinasUseCase
from src.application.use_cases.ingestar_nilm_disponibilidad import (
    IngestarNilmDisponibilidadUseCase,
    ResultadoIngestaNilmDisponibilidadDTO,
)
from src.domain.auth.services import roles_de_acceso_global
from src.domain.telemetria.ports import RepositorioDispositivosPort
from src.infrastructure.fastapi.dependencies import (
    get_disponibilidad_use_case,
    get_dispositivos_repository,
    get_exportar_disponibilidad_use_case,
    get_ingestar_nilm_disponibilidad_use_case,
    get_maquinas_use_case,
    get_usuario_actual,
    requiere_rol_escritura,
)
from src.infrastructure.fastapi.device_ownership import (
    verificar_propiedad_evento_disponibilidad,
    verificar_propiedad_maquina,
)
from src.infrastructure.fastapi.error_handler import manejar_error_http
from src.infrastructure.fastapi.routes.presupuestos_router import verificar_service_token
from src.infrastructure.settings.config import get_settings

router = APIRouter(
    prefix="/api/v1/disponibilidad",
    tags=["Disponibilidad de Máquina"],
    dependencies=[Depends(get_usuario_actual)],
)

internal_router = APIRouter(
    prefix="/api/v1/disponibilidad",
    tags=["Disponibilidad de Máquina"],
)


def _organizacion_de_claims(claims: dict[str, Any]) -> str | None:
    if claims.get("rol") == "superadmin":
        return None
    return claims.get("org")


@router.get("/maquinas", response_model=list[MaquinaResponseDTO])
def listar_maquinas(
    use_case: Annotated[GestionarMaquinasUseCase, Depends(get_maquinas_use_case)],
    claims: Annotated[dict, Depends(get_usuario_actual)],
    repo_dispositivos: Annotated[RepositorioDispositivosPort, Depends(get_dispositivos_repository)],
):
    if claims.get("rol") != "superadmin" and not claims.get("org"):
        return []
    try:
        maquinas = use_case.listar_maquinas(_organizacion_de_claims(claims))
        rol = claims.get("rol")
        es_global = rol in roles_de_acceso_global(get_settings().ROLES_ACCESO_GLOBAL_EXTRA)
        plantas_usuario = claims.get("plantas")
        if not es_global and plantas_usuario is not None:
            plantas_permitidas = set(plantas_usuario)
            maquinas_filtradas: list[MaquinaResponseDTO] = []
            for m in maquinas:
                if not m.dispositivo_id:
                    continue
                disp = repo_dispositivos.obtener_por_id(m.dispositivo_id)
                if disp is not None and disp.planta_id in plantas_permitidas:
                    maquinas_filtradas.append(m)
            return maquinas_filtradas
        return maquinas
    except Exception as e:
        manejar_error_http(e)


@router.get(
    "/maquinas/{maquina_id}",
    response_model=MaquinaResponseDTO,
    dependencies=[Depends(verificar_propiedad_maquina)],
)
def obtener_maquina(
    maquina_id: str,
    use_case: Annotated[GestionarMaquinasUseCase, Depends(get_maquinas_use_case)],
):
    try:
        return use_case.obtener_maquina(maquina_id)
    except Exception as e:
        manejar_error_http(e)


@router.post("/maquinas", response_model=MaquinaResponseDTO, dependencies=[Depends(requiere_rol_escritura)])
def registrar_maquina(
    dto: MaquinaCreateDTO,
    use_case: Annotated[GestionarMaquinasUseCase, Depends(get_maquinas_use_case)],
    claims: Annotated[dict, Depends(get_usuario_actual)],
):
    organizacion_id = _organizacion_de_claims(claims)
    if claims.get("rol") != "superadmin" and not organizacion_id:
        raise HTTPException(status_code=403, detail="sin_organizacion_asignada")
    try:
        return use_case.registrar_maquina(dto, organizacion_id)
    except Exception as e:
        manejar_error_http(e)


@router.patch(
    "/maquinas/{maquina_id}",
    response_model=MaquinaResponseDTO,
    dependencies=[Depends(requiere_rol_escritura), Depends(verificar_propiedad_maquina)],
)
def actualizar_maquina(
    maquina_id: str,
    dto: MaquinaUpdateDTO,
    use_case: Annotated[GestionarMaquinasUseCase, Depends(get_maquinas_use_case)],
):
    try:
        return use_case.actualizar_maquina(maquina_id, dto)
    except Exception as e:
        manejar_error_http(e)


@router.get(
    "/maquinas/{maquina_id}/histograma",
    response_model=HistogramaPotenciaResponseDTO,
    dependencies=[Depends(verificar_propiedad_maquina)],
)
def obtener_histograma(
    maquina_id: str,
    use_case: Annotated[GestionarMaquinasUseCase, Depends(get_maquinas_use_case)],
    dias: Annotated[int, Query(ge=1, le=90)] = 7,
):
    try:
        return use_case.calcular_histograma(maquina_id, dias=dias)
    except Exception as e:
        manejar_error_http(e)


@router.get(
    "/maquinas/{maquina_id}/eventos",
    response_model=list[EventoDisponibilidadResponseDTO],
    dependencies=[Depends(verificar_propiedad_maquina)],
)
def listar_eventos(
    maquina_id: str,
    use_case: Annotated[GestionarDisponibilidadUseCase, Depends(get_disponibilidad_use_case)],
    limite: Annotated[int, Query(ge=1, le=1000)] = 100,
):
    try:
        return use_case.listar_eventos(maquina_id, limite=limite)
    except Exception as e:
        manejar_error_http(e)


@router.get(
    "/maquinas/{maquina_id}/metricas-oee",
    response_model=MetricasDisponibilidadOEEResponseDTO,
    dependencies=[Depends(verificar_propiedad_maquina)],
)
def obtener_metricas_oee(
    maquina_id: str,
    use_case: Annotated[GestionarDisponibilidadUseCase, Depends(get_disponibilidad_use_case)],
    desde: Annotated[datetime | None, Query(description="Fecha inicio ISO8601")] = None,
    hasta: Annotated[datetime | None, Query(description="Fecha fin ISO8601")] = None,
    dias: Annotated[int, Query(ge=1, le=90, description="Días hacia atrás si no se especifica desde")] = 7,
):
    try:
        return use_case.calcular_metricas_oee(maquina_id, desde=desde, hasta=hasta, dias=dias)
    except Exception as e:
        manejar_error_http(e)


@router.post(
    "/eventos/{evento_id}/corregir",
    response_model=EventoDisponibilidadResponseDTO,
    dependencies=[Depends(requiere_rol_escritura), Depends(verificar_propiedad_evento_disponibilidad)],
)
@router.patch(
    "/eventos/{evento_id}/corregir",
    response_model=EventoDisponibilidadResponseDTO,
    dependencies=[Depends(requiere_rol_escritura), Depends(verificar_propiedad_evento_disponibilidad)],
)
def corregir_clasificacion(
    evento_id: int,
    dto: CorregirClasificacionRequestDTO,
    use_case: Annotated[GestionarDisponibilidadUseCase, Depends(get_disponibilidad_use_case)],
    claims: Annotated[dict, Depends(requiere_rol_escritura)],
):
    try:
        usuario_id = claims.get("sub", "desconocido")
        return use_case.corregir_clasificacion(evento_id, dto, usuario_id=usuario_id)
    except Exception as e:
        manejar_error_http(e)


@router.get(
    "/paradas-programadas",
    response_model=list[ParadaProgramadaResponseDTO],
    dependencies=[Depends(verificar_propiedad_maquina)],
)
def listar_paradas_programadas(
    use_case: Annotated[GestionarDisponibilidadUseCase, Depends(get_disponibilidad_use_case)],
    maquina_id: Annotated[str, Query()],
):
    try:
        return use_case.listar_paradas_programadas(maquina_id)
    except Exception as e:
        manejar_error_http(e)


@router.post(
    "/paradas-programadas",
    response_model=ParadaProgramadaResponseDTO,
    dependencies=[Depends(requiere_rol_escritura)],
)
def registrar_parada_programada(
    dto: ParadaProgramadaCreateDTO,
    use_case: Annotated[GestionarDisponibilidadUseCase, Depends(get_disponibilidad_use_case)],
    claims: Annotated[dict, Depends(requiere_rol_escritura)],
):
    organizacion_id = _organizacion_de_claims(claims)
    if claims.get("rol") != "superadmin" and not organizacion_id:
        raise HTTPException(status_code=403, detail="sin_organizacion_asignada")
    try:
        usuario_id = claims.get("sub")
        return use_case.registrar_parada_programada(dto, usuario_id=usuario_id, organizacion_id=organizacion_id)
    except Exception as e:
        manejar_error_http(e)


@router.get(
    "/maquinas/{maquina_id}/exportar/csv",
    dependencies=[Depends(verificar_propiedad_maquina)],
)
def exportar_disponibilidad_csv(
    maquina_id: str,
    use_case: Annotated[ExportarDisponibilidadUseCase, Depends(get_exportar_disponibilidad_use_case)],
    desde: Annotated[datetime | None, Query(description="Fecha inicio ISO8601")] = None,
    hasta: Annotated[datetime | None, Query(description="Fecha fin ISO8601")] = None,
    dias: Annotated[int, Query(ge=1, le=90, description="Días hacia atrás si no se especifica desde")] = 30,
):
    try:
        stream = use_case.ejecutar(maquina_id=maquina_id, desde=desde, hasta=hasta, dias=dias)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"disponibilidad_{maquina_id}_{ts}.csv"
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        return StreamingResponse(stream, media_type="text/csv; charset=utf-8", headers=headers)
    except Exception as e:
        manejar_error_http(e)


@internal_router.post(
    "/nilm/ingestar",
    response_model=ResultadoIngestaNilmDisponibilidadDTO,
    summary="Ingestar intervalos nilm.intervalos.v1 de forma idempotente en machine_availability_events",
)
def ingestar_nilm_disponibilidad(
    contrato: ContratoIntervalosNilmDTO,
    _token: Annotated[str, Depends(verificar_service_token)],
    use_case: Annotated[IngestarNilmDisponibilidadUseCase, Depends(get_ingestar_nilm_disponibilidad_use_case)],
) -> ResultadoIngestaNilmDisponibilidadDTO:
    """Punto de entrada interno (X-Service-Token) para ingesta diaria idempotente de datamaq-ml."""
    try:
        return use_case.ejecutar(contrato)
    except Exception as e:
        manejar_error_http(e)
