"""src/infrastructure/fastapi/routes/consumo_mqtt_router.py."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from src.application.dtos.consumo_mqtt_dto import ConsumoMqttResponseDTO
from src.application.dtos.tipos import FechaHoraUTC
from src.application.use_cases.consultar_consumo_mqtt import ConsultarConsumoMqttUseCase
from src.infrastructure.fastapi.dependencies import (
    get_consumo_mqtt_use_case,
    requiere_rol_superadmin,
)

router = APIRouter(
    prefix="/api/v1/telemetria",
    tags=["Telemetría"],
)


@router.get(
    "/consumo-mqtt",
    response_model=ConsumoMqttResponseDTO,
    dependencies=[Depends(requiere_rol_superadmin)],
)
def consultar_consumo_mqtt(
    device_uid: Annotated[str, Query(description="MAC o identificador único del medidor")],
    desde: Annotated[FechaHoraUTC, Query(description="Fecha y hora de inicio UTC")],
    hasta: Annotated[FechaHoraUTC, Query(description="Fecha y hora de fin UTC")],
    use_case: Annotated[ConsultarConsumoMqttUseCase, Depends(get_consumo_mqtt_use_case)],
) -> ConsumoMqttResponseDTO:
    """Consulta de solo lectura del consumo MQTT horario por dispositivo (Issue #93)."""
    try:
        return use_case.ejecutar(device_uid=device_uid, desde=desde, hasta=hasta)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
