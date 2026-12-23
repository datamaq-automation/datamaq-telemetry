"""src/domain/asistencia/textos_alarma.py — Alarmas contadas para el cliente, sin el mensaje técnico (#327)."""

from src.domain.telemetria.entities import AlertaDispositivo
from src.domain.telemetria.textos_alerta import SI_SE_REPITE

_MEDICION = f"la medición de este equipo puede no ser correcta. {SI_SE_REPITE}"
_SIN_VALOR = {
    "TI_INVERTIDO": _MEDICION,
    "TI_DESCONECTADO": _MEDICION,
    "TIS_EN_MISMA_FASE": _MEDICION,
    "CRUCE_TI_FASE": _MEDICION,
    "POTENCIA_NEGATIVA": _MEDICION,
    "SECUENCIA_FASES_INVERSA": f"el orden de las fases está invertido. {SI_SE_REPITE}",
    "SOBRECOMPENSACION_REACTIVA": "hay exceso de potencia reactiva capacitiva.",
    "RIESGO_RESONANCIA_CAPACITORES": "hay riesgo de resonancia con el banco de capacitores.",
    "CONECTIVIDAD_INESTABLE": "la señal de wifi del equipo es débil.",
    "PÉRDIDA_COMUNICACIÓN": "el equipo no envía datos.",
}
_CON_VALOR = {
    "FALTA_FASE": "falta tensión",
    "BAJA_TENSION": "tensión baja",
    "SOBRETENSION": "tensión alta",
    "DESBALANCE_TENSION": "diferencia de tensión entre fases",
    "DESBALANCE_CORRIENTE": "diferencia de corriente entre fases",
    "DESBALANCE_CORRIENTE_CRITICAL": "diferencia grande de corriente entre fases",
    "BAJO_FACTOR_POTENCIA": "factor de potencia bajo",
    "ALTO_THD_TENSION_WARNING": "distorsión armónica alta en la tensión",
    "ALTO_THD_TENSION_CRITICAL": "distorsión armónica muy alta en la tensión",
    "ALTO_THD_CORRIENTE": "distorsión armónica alta en la corriente",
}
_DESCONOCIDA = "el equipo registró un aviso."


def describir_alarma(alerta: AlertaDispositivo) -> str:
    """Un tipo nuevo sale con el texto general, nunca con el mensaje técnico."""
    return f"Alarma abierta: {_detalle(alerta)}"


def _detalle(alerta: AlertaDispositivo) -> str:
    texto = _CON_VALOR.get(alerta.tipo_alerta)
    if texto is None:
        return _SIN_VALOR.get(alerta.tipo_alerta, _DESCONOCIDA)
    if alerta.fase in ("R", "S", "T"):
        texto += f" en la fase {alerta.fase}"
    if alerta.valor_medido is not None:
        texto += f": {alerta.valor_medido:.2f} {alerta.unidad or ''}".rstrip().replace(".", ",")
    return texto + "."
