"""src/infrastructure/paho_mqtt/decodificacion_payload.py — De bytes MQTT a JSON, avisando lo que no entra."""

import json

from src.application.use_cases.ingesta.avisos_automate import AVISOS
from src.domain.telemetria.ports import LoggerPort


def _es_datalogger_automate(topico: str) -> bool:
    partes = topico.split("/")
    return len(partes) > 2 and partes[0] == "auto24v4m" and partes[2] == "datalogger"


def decodificar_payload(topico: str, cuerpo: bytes, maximo_bytes: int, logger: LoggerPort) -> dict | list | None:
    """Devuelve el objeto o la lista del mensaje; None si se descarta (queda registrado)."""
    if len(cuerpo) > maximo_bytes:
        logger.warning("mqtt_payload_descartado", topico=topico, tamano_bytes=len(cuerpo))
        return None
    try:
        texto = cuerpo.decode("utf-8")
        payload = json.loads(texto) if texto else {}
    except (ValueError, RecursionError) as e:
        if _es_datalogger_automate(topico):
            # fw V1.4.1 lo manda binario (#540). Sin muestras de su estructura no se decodifica.
            AVISOS.avisar(
                logger, "automate_datalogger_binario_sin_soporte", (topico,), topico=topico, tamano_bytes=len(cuerpo)
            )
        else:
            logger.exception("mqtt_payload_invalido", topico=topico, error=str(e))
        return None
    if not isinstance(payload, (dict, list)):
        logger.warning("mqtt_payload_no_dict", topico=topico)
        return None
    return payload
