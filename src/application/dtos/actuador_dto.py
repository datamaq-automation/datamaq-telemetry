"""src/application/dtos/actuador_dto.py."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ActuadorCreateDTO(BaseModel):
    """DTO para dar de alta un nuevo actuador IoT."""

    nombre: str = Field(..., min_length=2, max_length=120)
    planta_id: str = Field(..., validation_alias="plantaId", serialization_alias="plantaId")
    tuya_device_id: str = Field(
        ...,
        min_length=6,
        max_length=64,
        validation_alias="tuyaDeviceId",
        serialization_alias="tuyaDeviceId",
    )
    local_key: str = Field(
        ...,
        min_length=8,
        max_length=64,
        validation_alias="localKey",
        serialization_alias="localKey",
    )
    fabricante: str = Field("GRALF")
    modelo: str = Field("GF-SMBOX-PLUS")
    ip_lan: str | None = Field(None, validation_alias="ipLan", serialization_alias="ipLan")
    protocol_version: str = Field("3.4", validation_alias="protocolVersion", serialization_alias="protocolVersion")
    canal_dp: int = Field(1, ge=1, le=10, validation_alias="canalDp", serialization_alias="canalDp")
    tipo: str = Field("SIRENA_BALIZA")
    alerta_asignada: str = Field(
        "EXCESO_POTENCIA_CONTRATADA",
        validation_alias="alertaAsignada",
        serialization_alias="alertaAsignada",
    )
    accion_al_disparar: str = Field(
        "ACTIVAR",
        validation_alias="accionAlDisparar",
        serialization_alias="accionAlDisparar",
    )
    duracion_pulso_segundos: int | None = Field(
        None,
        ge=1,
        le=3600,
        validation_alias="duracionPulsoSegundos",
        serialization_alias="duracionPulsoSegundos",
    )
    rearme_automatico: bool = Field(
        True,
        validation_alias="rearmeAutomatico",
        serialization_alias="rearmeAutomatico",
    )
    nodo_unifilar_id: str | None = Field(
        None,
        validation_alias="nodoUnifilarId",
        serialization_alias="nodoUnifilarId",
    )

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class ActuadorUpdateDTO(BaseModel):
    """DTO para actualizar un actuador IoT existente."""

    nombre: str | None = Field(None, min_length=2, max_length=120)
    planta_id: str | None = Field(None, validation_alias="plantaId", serialization_alias="plantaId")
    tuya_device_id: str | None = Field(
        None,
        min_length=6,
        max_length=64,
        validation_alias="tuyaDeviceId",
        serialization_alias="tuyaDeviceId",
    )
    local_key: str | None = Field(
        None,
        min_length=8,
        max_length=64,
        validation_alias="localKey",
        serialization_alias="localKey",
    )
    fabricante: str | None = Field(None)
    modelo: str | None = Field(None)
    ip_lan: str | None = Field(None, validation_alias="ipLan", serialization_alias="ipLan")
    protocol_version: str | None = Field(
        None,
        validation_alias="protocolVersion",
        serialization_alias="protocolVersion",
    )
    canal_dp: int | None = Field(
        None,
        ge=1,
        le=10,
        validation_alias="canalDp",
        serialization_alias="canalDp",
    )
    tipo: str | None = Field(None)
    alerta_asignada: str | None = Field(
        None,
        validation_alias="alertaAsignada",
        serialization_alias="alertaAsignada",
    )
    accion_al_disparar: str | None = Field(
        None,
        validation_alias="accionAlDisparar",
        serialization_alias="accionAlDisparar",
    )
    duracion_pulso_segundos: int | None = Field(
        None,
        ge=1,
        le=3600,
        validation_alias="duracionPulsoSegundos",
        serialization_alias="duracionPulsoSegundos",
    )
    rearme_automatico: bool | None = Field(
        None,
        validation_alias="rearmeAutomatico",
        serialization_alias="rearmeAutomatico",
    )
    esta_activo: bool | None = Field(None, validation_alias="estaActivo", serialization_alias="estaActivo")
    nodo_unifilar_id: str | None = Field(
        None,
        validation_alias="nodoUnifilarId",
        serialization_alias="nodoUnifilarId",
    )

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class ActuadorResponseDTO(BaseModel):
    """DTO de respuesta para un actuador IoT."""

    id: str
    planta_id: str = Field(validation_alias="plantaId", serialization_alias="plantaId")
    organizacion_id: str = Field(validation_alias="organizacionId", serialization_alias="organizacionId")
    nombre: str
    fabricante: str
    modelo: str
    tuya_device_id: str = Field(validation_alias="tuyaDeviceId", serialization_alias="tuyaDeviceId")
    local_key: str = Field(validation_alias="localKey", serialization_alias="localKey")
    ip_lan: str | None = Field(None, validation_alias="ipLan", serialization_alias="ipLan")
    protocol_version: str = Field(validation_alias="protocolVersion", serialization_alias="protocolVersion")
    canal_dp: int = Field(validation_alias="canalDp", serialization_alias="canalDp")
    tipo: str
    estado: str
    alerta_asignada: str = Field(validation_alias="alertaAsignada", serialization_alias="alertaAsignada")
    accion_al_disparar: str = Field(
        validation_alias="accionAlDisparar",
        serialization_alias="accionAlDisparar",
    )
    duracion_pulso_segundos: int | None = Field(
        None,
        validation_alias="duracionPulsoSegundos",
        serialization_alias="duracionPulsoSegundos",
    )
    rearme_automatico: bool = Field(
        validation_alias="rearmeAutomatico",
        serialization_alias="rearmeAutomatico",
    )
    esta_activo: bool = Field(validation_alias="estaActivo", serialization_alias="estaActivo")
    nodo_unifilar_id: str | None = Field(
        None,
        validation_alias="nodoUnifilarId",
        serialization_alias="nodoUnifilarId",
    )
    ultimo_comando_en: datetime | None = Field(
        None,
        validation_alias="ultimoComandoEn",
        serialization_alias="ultimoComandoEn",
    )
    creado_en: datetime = Field(validation_alias="creadoEn", serialization_alias="creadoEn")
    actualizado_en: datetime = Field(validation_alias="actualizadoEn", serialization_alias="actualizadoEn")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class ComandoActuadorDTO(BaseModel):
    """DTO para enviar comandos manuales a un actuador IoT."""

    accion: str
    duracion_segundos: int | None = Field(
        None,
        ge=1,
        le=3600,
        validation_alias="duracionSegundos",
        serialization_alias="duracionSegundos",
    )

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)
