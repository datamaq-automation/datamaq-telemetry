"""src/infrastructure/fastapi/routes/asistente_router.py — Ruta heredada del asistente conversacional (#321).

El asistente se retiró. La ruta queda, con una respuesta fija, hasta que la app publicada deje de llamarla.
"""

from fastapi import APIRouter, Depends

from src.application.dtos.asistente_dto import PreguntaRequestDTO, PreguntaResponseDTO
from src.infrastructure.fastapi.dependencies import get_usuario_actual

router = APIRouter(prefix="/api/v1/asistente", tags=["Asistente (retirado)"])

# Nombra solo lo que la app publicada ya muestra: la pantalla de asistencia técnica puede llegar después.
RESPUESTA_FIJA = (
    "Este asistente ya no responde preguntas. Para recibir ayuda, usá la opción «Soporte Técnico WhatsApp» del menú: "
    "te contesta una persona del equipo de DataMaq."
)


@router.post(
    "/preguntar",
    response_model=PreguntaResponseDTO,
    dependencies=[Depends(get_usuario_actual)],
    deprecated=True,
    summary="Retirada: responde un texto fijo que deriva al soporte",
)
def preguntar(_dto: PreguntaRequestDTO) -> PreguntaResponseDTO:
    """No lee datos de la planta, no guarda la pregunta y no la envía a terceros."""
    return PreguntaResponseDTO(respuesta=RESPUESTA_FIJA)
