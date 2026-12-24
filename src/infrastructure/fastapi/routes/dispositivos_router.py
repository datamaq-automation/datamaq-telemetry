"""src/infrastructure/fastapi/routes/dispositivos_router.py."""

from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from src.application.dtos.audit_dto import RegistrarAuditLogDTO
from src.application.dtos.dispositivo_dto import (
    CalibracionDispositivoRequestDTO,
    CalibracionDispositivoResponseDTO,
    DispositivoCreateDTO,
    DispositivoResponseDTO,
    DispositivoUpdateDTO,
)
from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.application.use_cases.gestionar_auditoria import RegistrarEventoAuditoriaUseCase
from src.application.use_cases.gestionar_dispositivos import GestionarDispositivosUseCase
from src.domain.auth.services import roles_de_acceso_global
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import (
    get_dispositivos_use_case,
    get_mqtt_listener,
    get_registrar_auditoria_use_case,
    get_usuario_actual,
    requiere_rol_escritura,
    requiere_rol_superadmin,
)
from src.infrastructure.fastapi.dependencies_calibracion import get_actualizar_calibracion_service
from src.infrastructure.fastapi.device_ownership import verificar_propiedad_dispositivo
from src.infrastructure.fastapi.error_handler import manejar_error_http
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.settings.config import get_settings

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/dispositivos",
    tags=["Dispositivos"],
    dependencies=[Depends(get_usuario_actual)],
)

PlantaPermitida = Annotated[str | None, Depends(resolver_planta_permitida)]


@router.get("", response_model=list[DispositivoResponseDTO])
def list_dispositivos(
    request: Request,
    use_case: Annotated[GestionarDispositivosUseCase, Depends(get_dispositivos_use_case)],
    claims: Annotated[dict, Depends(get_usuario_actual)],
    planta_id: PlantaPermitida,
):
    rol = claims.get("rol")
    if rol in roles_de_acceso_global(get_settings().ROLES_ACCESO_GLOBAL_EXTRA):
        organizacion_id = None
        if "planta_id" not in request.query_params:
            planta_id = None
    else:
        organizacion_id = claims.get("org")
        if organizacion_id is None:
            # Sin organización asignada: no hay nada que listar (fail-closed).
            return []
        if planta_id is None:
            # Con alguna planta permitida, `resolver_planta_permitida` devuelve siempre una (la activa). Un None
            # acá quiere decir "ninguna permitida" (fail-close, #85), no "todas": el repositorio lee None como
            # "todas las plantas de la organización" (datamaq#125).
            return []
    return use_case.listar_dispositivos(planta_id, organizacion_id=organizacion_id)


@router.get(
    "/{device_id}",
    response_model=DispositivoResponseDTO,
    dependencies=[Depends(verificar_propiedad_dispositivo)],
)
def get_dispositivo(
    device_id: str,
    use_case: Annotated[GestionarDispositivosUseCase, Depends(get_dispositivos_use_case)],
):
    try:
        return use_case.obtener_dispositivo(device_id)
    except Exception as e:
        manejar_error_http(e)


@router.post("", response_model=DispositivoResponseDTO, dependencies=[Depends(requiere_rol_escritura)])
def register_dispositivo(
    dto: DispositivoCreateDTO,
    use_case: Annotated[GestionarDispositivosUseCase, Depends(get_dispositivos_use_case)],
    claims: Annotated[dict, Depends(get_usuario_actual)],
    acceso_plantas: Annotated[GestionarAccesoPlantasUseCase, Depends(get_acceso_plantas_use_case)],
):
    # La planta destino tiene que ser una que el usuario puede ver: de su organización y de sus plantas asignadas.
    # Una ajena o inexistente responde 404. El superadmin no tiene filtro (datamaq#132). Sin planta_id el alta sigue
    # permitida, como antes: queda como pregunta para el dueño.
    if dto.planta_id is not None and not _es_superadmin_o_sin_auth(claims):
        resolver_planta_permitida(claims=claims, acceso_plantas=acceso_plantas, planta_id=dto.planta_id)
    try:
        return use_case.registrar_dispositivo(dto, puede_calibrar=_es_superadmin_o_sin_auth(claims))
    except Exception as e:
        manejar_error_http(e)


def _auditar_cambios_dispositivo(
    audit_use_case: RegistrarEventoAuditoriaUseCase | None,
    dev_previo: object | None,
    dev_guardado: object,
    device_id: str,
    claims: dict | None,
    request: Request | None,
) -> None:
    """Compara lo que había con lo que quedó en la base, no con lo que se pidió (#328)."""
    if audit_use_case is None or dev_previo is None:
        return
    ip = request.client.host if request and request.client else None
    user_agent = request.headers.get("User-Agent") if request else None
    actor_id = claims.get("sub") if claims else None
    actor_email = claims.get("usuario") if claims else None

    # 1. Cambios de calibración técnica
    campos_calibracion = (
        "tipo_instalacion",
        "fases_con_ti",
        "ct_fases_invertidas",
        "correccion_angular_fases",
    )
    cambios_calibracion = {
        c: {"anterior": getattr(dev_previo, c, None), "nuevo": getattr(dev_guardado, c, None)}
        for c in campos_calibracion
        if getattr(dev_guardado, c, None) != getattr(dev_previo, c, None)
    }
    if cambios_calibracion:
        try:
            audit_use_case.ejecutar(
                RegistrarAuditLogDTO(
                    categoria="METROLOGIA",
                    accion="CALIBRACION_ACTUALIZADA",
                    resultado="EXITO",
                    actor_usuario_id=actor_id,
                    actor_email=actor_email,
                    actor_ip=ip,
                    actor_user_agent=user_agent,
                    recurso_tipo="dispositivo",
                    recurso_id=device_id,
                    metadatos=cambios_calibracion,
                )
            )
        except Exception:
            logger.exception("auditoria_dispositivo_calibracion_fallo", device_id=device_id)

    # 2. Cambio de tarifa
    prev_tarifa = getattr(dev_previo, "categoria_tarifaria", None)
    nueva_tarifa = getattr(dev_guardado, "categoria_tarifaria", None)
    if nueva_tarifa != prev_tarifa:
        try:
            audit_use_case.ejecutar(
                RegistrarAuditLogDTO(
                    categoria="METROLOGIA",
                    accion="TARIFA_ACTUALIZADA",
                    resultado="EXITO",
                    actor_usuario_id=actor_id,
                    actor_email=actor_email,
                    actor_ip=ip,
                    actor_user_agent=user_agent,
                    recurso_tipo="dispositivo",
                    recurso_id=device_id,
                    metadatos={
                        "categoria_tarifaria": {
                            "anterior": prev_tarifa,
                            "nuevo": nueva_tarifa,
                        }
                    },
                )
            )
        except Exception:
            logger.exception("auditoria_dispositivo_tarifa_fallo", device_id=device_id)


def _es_superadmin_o_sin_auth(claims: dict | None) -> bool:
    """Sin filtro: superadmin, o modo sin autenticación (desarrollo), igual que device_ownership."""
    return (claims or {}).get("rol") == "superadmin" or not get_settings().AUTH_REQUIRED


# Primero el rol, después la propiedad del medidor (organización y planta, como el resto de las rutas /{device_id}):
# sin esto un usuario restringido a una planta editaba un medidor de otra (datamaq#133). Las dependencias van en línea
# en cada decorador: el generador de la matriz de roles solo lee listas literales.
@router.put(
    "/{device_id}",
    response_model=DispositivoResponseDTO,
    dependencies=[Depends(requiere_rol_escritura), Depends(verificar_propiedad_dispositivo)],
)
@router.patch(
    "/{device_id}",
    response_model=DispositivoResponseDTO,
    dependencies=[Depends(requiere_rol_escritura), Depends(verificar_propiedad_dispositivo)],
)
def update_dispositivo(
    device_id: str,
    dto: DispositivoUpdateDTO,
    use_case: Annotated[GestionarDispositivosUseCase, Depends(get_dispositivos_use_case)],
    acceso_plantas: Annotated[GestionarAccesoPlantasUseCase, Depends(get_acceso_plantas_use_case)],
    request: Request,
    claims: Annotated[dict | None, Depends(get_usuario_actual)] = None,
    audit_use_case: Annotated[RegistrarEventoAuditoriaUseCase | None, Depends(get_registrar_auditoria_use_case)] = None,
):
    # Mover el medidor a otra planta: la de destino también tiene que ser una planta permitida del usuario.
    if dto.planta_id is not None and not _es_superadmin_o_sin_auth(claims):
        resolver_planta_permitida(claims=claims or {}, acceso_plantas=acceso_plantas, planta_id=dto.planta_id)
    try:
        dev_previo = None
        if audit_use_case is not None:
            try:
                dev_previo = use_case.obtener_dispositivo(device_id)
            except Exception:
                dev_previo = None

        resultado = use_case.actualizar_dispositivo_de_organizacion(
            device_id,
            dto,
            organizacion_id=(claims or {}).get("org"),
            es_superadmin=_es_superadmin_o_sin_auth(claims),
        )
        _auditar_cambios_dispositivo(audit_use_case, dev_previo, resultado, device_id, claims, request)
        return resultado
    except Exception as e:
        manejar_error_http(e)


@router.post(
    "/{device_id}/realtime",
    # Primero el rol, después la propiedad (organización y planta, como el resto de las rutas /{device_id}): sin
    # esto un usuario restringido a una planta ordenaba una ráfaga sobre un medidor de otra (datamaq#126).
    dependencies=[Depends(requiere_rol_escritura), Depends(verificar_propiedad_dispositivo)],
)
def activate_realtime_mode(
    device_id: str,
    use_case: Annotated[GestionarDispositivosUseCase, Depends(get_dispositivos_use_case)],
    claims: Annotated[dict, Depends(get_usuario_actual)],
    segundos: int = Query(120, ge=10, le=600),
):
    try:
        # Misma regla que el listado: superadmin sin filtro; el resto, solo dispositivos de su organización (#99).
        if claims.get("rol") == "superadmin":
            disp = use_case.obtener_dispositivo(device_id)
        else:
            disp = use_case.obtener_dispositivo_de_organizacion(device_id, claims.get("org"))
        listener = get_mqtt_listener()
        enviado = False
        if listener:
            enviado = listener.activar_tiempo_real_dispositivo(disp.device_uid, segundos=segundos)
        return {
            "status": "ok" if enviado else "mqtt_offline",
            "device_id": disp.id,
            "device_uid": disp.device_uid,
            "tiempo_real_activado": enviado,
            "segundos": segundos,
        }
    except Exception as e:
        manejar_error_http(e)


@router.patch(
    "/{dispositivo_id}/calibracion",
    response_model=CalibracionDispositivoResponseDTO,
    status_code=status.HTTP_200_OK,
    summary="Actualizar calibración de transformadores de corriente y fasores",
    dependencies=[Depends(requiere_rol_superadmin), Depends(verificar_propiedad_dispositivo)],
)
def actualizar_calibracion_endpoint(
    dispositivo_id: str,
    payload: CalibracionDispositivoRequestDTO,
    usuario_actual: Annotated[dict[str, Any], Depends(get_usuario_actual)],
    servicio_calibracion: Annotated[Any, Depends(get_actualizar_calibracion_service)],
) -> CalibracionDispositivoResponseDTO:
    """Actualiza la calibración del medidor de forma atómica y trazable (solo superadmin)."""
    campos_a_mutar = {k: v for k, v in payload.model_dump(exclude={"motivo"}, exclude_unset=True).items()}
    usuario_id = str(usuario_actual.get("id") or usuario_actual.get("sub") or "SISTEMA")
    try:
        dev = servicio_calibracion(
            dispositivo_id=dispositivo_id,
            usuario_id=usuario_id,
            campos=campos_a_mutar,
            motivo=payload.motivo,
        )
        return CalibracionDispositivoResponseDTO(
            id=dev.id,
            device_uid=dev.device_uid,
            orden_fases=dev.orden_fases,
            invertido=bool(dev.invertido),
            polaridad_ti=dev.polaridad_ti,
            offsets_angulares=dev.offsets_angulares,
            ct_ratio=dev.ct_ratio,
            updated_at=dev.updated_at,
            mensaje="Calibración actualizada exitosamente",
        )
    except ValueError as e:
        msg = str(e)
        if "no se encontró" in msg.lower() or "no encontrado" in msg.lower():
            raise HTTPException(status_code=404, detail=msg) from e
        raise HTTPException(status_code=422, detail=msg) from e
