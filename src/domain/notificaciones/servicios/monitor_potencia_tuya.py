"""src/domain/notificaciones/servicios/monitor_potencia_tuya.py."""

from typing import Any


class MonitorPotenciaTuyaService:
    """Servicio que evalúa alarmas de potencia con histéresis y regla de 14 minutos."""

    UMBRAL_ACTIVACION = 90.0
    UMBRAL_DESACTIVACION = 85.0

    def evaluar_alarma(
        self,
        minuto_actual: int = 0,
        potencia_promedio_bloque_w: float = 0.0,
        potencia_promedio_anterior_w: float = 0.0,
        potencia_contratada_w: float = 0.0,
        alarma_sonora_activa: bool = False,
        evaluar_cualquier_minuto: bool = False,
        *,
        potencia_adquirida_w: float | None = None,
    ) -> dict[str, Any]:
        """Evalúa si debe activarse/desactivarse la alarma basada en la regla de 14 min o histéresis legacy.

        Args:
            minuto_actual: Minuto actual del bloque de 15 minutos (0-14).
            potencia_promedio_bloque_w: Potencia promedio en el bloque actual.
            potencia_promedio_anterior_w: Potencia promedio en el bloque anterior (cerrado).
            potencia_contratada_w: Potencia contratada en watts.
            alarma_sonora_activa: Estado actual de la alarma.
            evaluar_cualquier_minuto: Si es True, evalúa disparo sin esperar al minuto 14.
            potencia_adquirida_w: (Legacy) Potencia adquirida puntual para evaluación por histéresis.

        Returns:
            Dict con decisión de alarma y valores actuales.
        """
        # Modo retrocompatible si se llama con potencia_adquirida_w
        if potencia_adquirida_w is not None:
            if potencia_contratada_w <= 0:
                return {
                    "alarma_activar": False,
                    "potencia_adquirida_w": potencia_adquirida_w,
                    "potencia_contratada_w": potencia_contratada_w,
                    "porcentaje_uso": 0.0,
                }

            porcentaje = (potencia_adquirida_w / potencia_contratada_w) * 100

            if porcentaje >= self.UMBRAL_ACTIVACION:
                alarma_nueva = True
            elif porcentaje < self.UMBRAL_DESACTIVACION:
                alarma_nueva = False
            else:
                alarma_nueva = alarma_sonora_activa

            return {
                "alarma_activar": alarma_nueva,
                "potencia_adquirida_w": potencia_adquirida_w,
                "potencia_contratada_w": potencia_contratada_w,
                "porcentaje_uso": porcentaje,
            }

        # Nueva lógica de evaluación en minuto 14 y penalidad
        if potencia_contratada_w <= 0:
            return {
                "alarma_activar": False,
                "penalidad_aplicada": False,
                "porcentaje_uso": 0.0,
            }

        porcentaje = round((potencia_promedio_bloque_w / potencia_contratada_w) * 100, 2)

        # Disparo en el minuto 14 (o en cualquier minuto si evaluar_cualquier_minuto=True)
        # si supera la potencia contratada
        alarma_nueva = False
        if (minuto_actual == 14 or evaluar_cualquier_minuto) and potencia_promedio_bloque_w >= potencia_contratada_w:
            alarma_nueva = True

        # Penalidad aplicada si el bloque anterior superó
        penalidad_aplicada = potencia_promedio_anterior_w > potencia_contratada_w

        return {
            "alarma_activar": alarma_nueva,
            "penalidad_aplicada": penalidad_aplicada,
            "porcentaje_uso": porcentaje,
        }
