"""src/application/dtos/asistente_dto.py — DTOs de la ruta heredada `/asistente/preguntar` (#321)."""

from pydantic import BaseModel, Field


class PreguntaRequestDTO(BaseModel):
    """Pedido que manda la app publicada. Ningún campo se lee ni se guarda; quedan para no romper el contrato."""

    pregunta: str = Field(..., min_length=2, description="Se valida por compatibilidad; no se lee ni se guarda")
    conversacion_id: str | None = Field(default=None, description="Sin uso", deprecated=True)
    usuario_consiente_envio_groq: bool = Field(default=False, description="Sin uso", deprecated=True)


class PreguntaResponseDTO(BaseModel):
    """Forma que valida la app publicada. Los campos de Groq quedan fijos: no hay envío a terceros."""

    respuesta: str = Field(..., description="Texto fijo que deriva al soporte")
    intencion_detectada: str | None = None
    consentimiento_requerido: bool = False
    enviado_a_groq: bool = False
    razon_sin_groq: str | None = None
