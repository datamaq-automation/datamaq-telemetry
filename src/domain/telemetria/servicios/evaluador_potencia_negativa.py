"""src/domain/telemetria/servicios/evaluador_potencia_negativa.py — Detección de potencia negativa/inyección."""

from __future__ import annotations

from datetime import datetime, timezone

from src.domain.telemetria.entities import (
    AlertaDispositivo,
    LecturaInstantanea,
    SeveridadAlerta,
)
from src.domain.telemetria.textos_alerta import AVISO_TABLERO
from src.domain.telemetria.value_objects import PotenciaAparente

# Con solo el banco de capacitores conectado casi toda la potencia es reactiva: cos φ ≈ 0. Ahí P = S·cos φ, y un error de
# ángulo pequeño del TI le cambia el signo: 1° equivale al 1,7 % de S. Un 3 % tolera 1,7° y deja afuera las 167 falsas
# alarmas medidas en un transformador (|P| < 1 % de S). Un TI invertido con carga normal da |P| de más del 80 % de S.
# Costo aceptado: con la planta casi parada, un TI invertido se detecta recién cuando vuelve la carga (#329).
FRACCION_MINIMA_DE_S = 0.03


def es_despreciable_frente_a_s(p_w: float, s: PotenciaAparente | None, fraccion_minima: float) -> bool:
    """True si |P| no supera esa fracción de S. Sin S (o con S en cero) no se puede comparar: False."""
    return s is not None and s.va > 0 and abs(p_w) <= fraccion_minima * s.va


class EvaluadorPotenciaNegativaService:
    """Detección de inyección indeseada de potencia (P < 0)."""

    @staticmethod
    def evaluar_alerta_potencia_negativa(
        dispositivo_id: str,
        lectura: LecturaInstantanea,
        tipo_instalacion: str = "CONSUMO",
        umbral_p_minima_w: float = -100.0,
        fraccion_minima_s: float = FRACCION_MINIMA_DE_S,
    ) -> AlertaDispositivo | None:
        """Detecta inyeccion indeseada de potencia (P < 0).

        En instalacion de CONSUMO, P < 0 es anomalo (medidor mide al reves,
        TI invertida, o rotacion angular mal calibrada). Tiene que superar además una fracción de S.
        """
        if tipo_instalacion == "GENERACION_FV":
            return None

        p_obj = lectura.potencia_activa_total
        if p_obj is None:
            return None

        p_val = p_obj.vatios
        if p_val >= umbral_p_minima_w:
            return None
        if es_despreciable_frente_a_s(p_val, lectura.potencia_aparente_total, fraccion_minima_s):
            return None

        t_disparo = (
            lectura.registrado_en if lectura and lectura.registrado_en is not None else datetime.now(timezone.utc)
        )

        return AlertaDispositivo(
            id=None,
            dispositivo_id=dispositivo_id,
            tipo_alerta="POTENCIA_NEGATIVA",
            severidad=SeveridadAlerta.CRITICAL,
            mensaje=(
                f"Inyección de potencia detectada: P={p_val:.1f} W (< {umbral_p_minima_w:.0f} W). {AVISO_TABLERO}"
            ),
            disparada_en=t_disparo,
            fase="TOTAL",
            valor_medido=p_val,
            valor_umbral=umbral_p_minima_w,
            unidad="W",
            categoria="POLARIDAD_TI",
            observaciones="Si la planta no genera energía, la potencia medida puede no ser correcta.",
        )
