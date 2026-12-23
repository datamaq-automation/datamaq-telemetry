"""src/domain/asistencia/aviso_en_vivo.py — Quién se entera de que cambió una conversación (#325)."""

from dataclasses import dataclass

from src.domain.telemetria.servicios.aislamiento_broadcast import debe_recibir_evento


@dataclass(frozen=True)
class CambioConversacion:
    """`planta_id` y `organizacion_id` van solo si ya hay caso."""

    conversacion_id: str
    autor_id: str
    caso_id: str | None = None
    planta_id: str | None = None
    organizacion_id: str | None = None


@dataclass(frozen=True)
class Espectador:
    usuario_id: str | None
    es_superadmin: bool
    organizacion_id: str | None
    plantas_permitidas: frozenset[str] | None


def debe_enterarse(cambio: CambioConversacion, espectador: Espectador) -> bool:
    """Sin caso, solo el autor: ni el superadmin. Con caso, quien vea la planta, igual que en las rutas de casos."""
    if cambio.caso_id is None:
        return not espectador.es_superadmin and espectador.usuario_id == cambio.autor_id
    return debe_recibir_evento(
        espectador.es_superadmin,
        espectador.organizacion_id,
        cambio.organizacion_id,
        espectador.plantas_permitidas,
        cambio.planta_id,
    )
