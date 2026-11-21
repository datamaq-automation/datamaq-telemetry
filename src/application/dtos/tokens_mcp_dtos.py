"""src/application/dtos/tokens_mcp_dtos.py — DTOs para Tokens de Acceso Personal (PAT) de MCP."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CrearTokenMcpRequestDTO(BaseModel):
    """Solicitud de creación de un nuevo token PAT."""

    model_config = ConfigDict(extra="forbid")

    nombre: str = Field(min_length=1, max_length=100, description="Nombre descriptivo del conector o herramienta")
    dias_vigencia: int = Field(
        default=90,
        ge=1,
        le=180,
        description="Días de vigencia del token (mínimo 1, máximo 180 bajo ISO/IEC 27001)",
    )


class CrearTokenMcpResponseDTO(BaseModel):
    """Respuesta con el secreto plano entregado una única vez al crearse."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    nombre: str
    token_secreto: str
    prefijo: str
    expira_en: datetime
    creado_en: datetime


class TokenMcpItemDTO(BaseModel):
    """Resumen de un token PAT activo para visualización en listas seguras."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    nombre: str
    prefijo: str
    creado_en: datetime
    ultimo_uso_en: datetime | None = None
    expira_en: datetime | None = None


class RevocarTokenMcpResponseDTO(BaseModel):
    """Respuesta de confirmación de revocación."""

    exito: bool
    mensaje: str = "Token revocado correctamente"
