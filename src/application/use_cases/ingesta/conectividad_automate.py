"""src/application/use_cases/ingesta/conectividad_automate.py — Presencia y cortes del Automate 24V-4M.

Keep-alive (#537) y transiciones de conectividad (#538, decisión 2026-11-23). El estado previo se lee de la
tabla de transiciones, no del dispositivo: la ingesta ya lo marca en línea antes de poder compararlo.
"""

from datetime import datetime
from typing import Any

from src.application.use_cases.ingesta.avisos_automate import AVISOS
from src.domain.automate.entities import TransicionConectividadAutomate
from src.domain.automate.ports import RepositorioTransicionesConectividadPort
from src.domain.automate.value_objects import OrigenTransicionConectividad
from src.domain.telemetria.ports import LoggerPort, RepositorioDispositivosPort
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress

_CLAVES_DE_AVISO = ("onoff", "estado", "status", "v")
_VALORES_DE_DESCONEXION = ("0", "false", "offline")


def mac_de_automate(identificador: str) -> MacAddress | None:
    """MAC del segmento `{id}` del tópico, o None si no tiene forma de MAC."""
    limpio = identificador.replace(":", "").replace("-", "").upper()
    # Ajuste a 12 caracteres hex si es más corto o de formato propio
    limpio = limpio.zfill(12)[-12:]
    try:
        return MacAddress(limpio)
    except ValueError:
        return None


def es_aviso_de_desconexion(payload: Any) -> bool:
    """True solo si `onoff` declara la desconexión (testamento LWT).

    El equipo además publica `onoff` al encender (`device_info`, `power_on`, `power_off`): eso es presencia.
    """
    if not isinstance(payload, dict):
        return False
    return any(str(payload[clave]).lower() in _VALORES_DE_DESCONEXION for clave in _CLAVES_DE_AVISO if clave in payload)


def registrar_transicion(
    repo: RepositorioTransicionesConectividadPort | None,
    dispositivo_id: str,
    estado: EstadoDispositivo,
    momento: datetime,
    origen: OrigenTransicionConectividad,
) -> None:
    """Guarda la transición solo si cambia el último estado registrado del equipo."""
    if repo is None:
        return
    ultima = repo.ultima_transicion(dispositivo_id)
    if ultima is not None and ultima.estado == estado:
        return
    repo.guardar(
        TransicionConectividadAutomate(dispositivo_id=dispositivo_id, estado=estado, t_utc=momento, origen=origen)
    )


def registrar_latido_automate(
    repo_dispositivos: RepositorioDispositivosPort,
    repo_transiciones: RepositorioTransicionesConectividadPort | None,
    topico: str,
    ahora: datetime,
    logger: LoggerPort | None = None,
) -> bool:
    """`auto24v4m/{id}/ka`: actualiza el último visto de un equipo ya conocido. Nunca auto-registra."""
    partes = topico.split("/")
    mac = mac_de_automate(partes[1]) if len(partes) > 2 else None
    dispositivo = repo_dispositivos.obtener_por_uid(mac) if mac is not None else None
    if dispositivo is None:
        return False
    if not dispositivo.esta_activo:
        AVISOS.avisar(logger, "automate_descartado_inactivo", (dispositivo.id,), subtopico="ka")
        return False
    registrar_transicion(
        repo_transiciones, dispositivo.id, EstadoDispositivo.ONLINE, ahora, OrigenTransicionConectividad.HEARTBEAT
    )
    repo_dispositivos.actualizar_heartbeat(dispositivo.id, EstadoDispositivo.ONLINE, ahora)
    return True
