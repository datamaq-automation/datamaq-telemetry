# src/application/use_cases/generar_diagnostico_factura.py
import math

from src.application.dtos.factura_dtos import (
    DiagnosticoFacturaDTO,
    FacturaParseadaDTO,
)


class GenerarDiagnosticoFacturaUseCase:
    """Genera un diagnóstico técnico y económico sin persistir información."""

    COS_PHI_OBJETIVO = 0.98
    UMBRAL_COS_PHI = 0.95

    def ejecutar(self, factura: FacturaParseadaDTO) -> DiagnosticoFacturaDTO:
        recomendaciones: list[str] = []
        parametros = self._construir_parametros(factura)

        self._evaluar_potencias(factura, recomendaciones)

        cos_phi = factura.cos_phi
        compensacion_kvar = self._evaluar_factor_potencia(factura, recomendaciones)

        total_recargos = self._calcular_total_recargos(factura)
        if total_recargos is not None:
            parametros["recargosIdentificadosArs"] = total_recargos

        ahorro_mensual = self._calcular_ahorro_mensual_estimado(factura)
        resumen = self._construir_resumen(factura, total_recargos, compensacion_kvar, ahorro_mensual)

        if not recomendaciones:
            recomendaciones.append(
                "Se necesitan más datos de potencia y energía para emitir recomendaciones específicas."
            )

        return DiagnosticoFacturaDTO(
            resumen_ejecutivo=resumen,
            parametros_tecnicos=parametros,
            recomendaciones=recomendaciones,
            cos_phi_actual=cos_phi,
            potencia_reactiva_compensacion_kvar=compensacion_kvar,
            ahorro_mensual_estimado_ars=ahorro_mensual,
        )

    def _construir_parametros(self, factura: FacturaParseadaDTO) -> dict[str, float | str | None]:
        return {
            "distribuidora": factura.distribuidora,
            "periodo": factura.periodo,
            "potenciaContratadaPuntaKw": factura.potencia_contratada_punta_kw,
            "potenciaContratadaFueraPuntaKw": factura.potencia_contratada_fuera_punta_kw,
            "potenciaRegistradaPuntaKw": factura.potencia_registrada_punta_kw,
            "potenciaRegistradaFueraPuntaKw": factura.potencia_registrada_fuera_punta_kw,
        }

    def _evaluar_potencias(self, factura: FacturaParseadaDTO, recomendaciones: list[str]) -> None:
        contratada = factura.potencia_contratada_punta_kw
        registrada = factura.potencia_registrada_punta_kw

        if contratada is not None and registrada is not None:
            if registrada > contratada:
                recomendaciones.append(
                    "La potencia registrada en punta supera la contratada. "
                    "Conviene evaluar un ajuste de potencia contratada y revisar "
                    "la simultaneidad de las cargas."
                )
            else:
                recomendaciones.append("La potencia registrada en punta no supera la potencia contratada.")

        contratada_fuera = factura.potencia_contratada_fuera_punta_kw
        registrada_fuera = factura.potencia_registrada_fuera_punta_kw

        if contratada_fuera is not None and registrada_fuera is not None and registrada_fuera > contratada_fuera:
            recomendaciones.append(
                "La potencia registrada fuera de punta supera la contratada. "
                "Se recomienda revisar el perfil de demanda."
            )

    def _evaluar_factor_potencia(self, factura: FacturaParseadaDTO, recomendaciones: list[str]) -> float | None:
        cos_phi = factura.cos_phi

        if cos_phi is None:
            recomendaciones.append(
                "La factura no aporta un coseno phi identificable. "
                "Se necesita ese dato para dimensionar la compensación reactiva."
            )
            return None

        if not 0 < cos_phi <= 1:
            raise ValueError("El coseno phi debe ser mayor que 0 y menor o igual a 1.")

        if cos_phi < self.UMBRAL_COS_PHI:
            recomendaciones.append(
                "El factor de potencia está por debajo de 0,95. "
                "Se recomienda evaluar compensación de energía reactiva "
                "mediante un banco automático de capacitores."
            )
        else:
            recomendaciones.append("El factor de potencia informado cumple el umbral de 0,95.")

        potencia_activa_kw = factura.potencia_maxima_registrada_kw

        if potencia_activa_kw is None or cos_phi >= self.COS_PHI_OBJETIVO:
            return None

        tangente_actual = math.tan(math.acos(cos_phi))
        tangente_objetivo = math.tan(math.acos(self.COS_PHI_OBJETIVO))

        return max(
            0.0,
            potencia_activa_kw * (tangente_actual - tangente_objetivo),
        )

    def _calcular_total_recargos(self, factura: FacturaParseadaDTO) -> float | None:
        recargos = [
            valor
            for valor in (
                factura.recargo_reactiva_ars,
                factura.recargo_exceso_potencia_ars,
            )
            if valor is not None
        ]
        return sum(recargos) if recargos else None

    def _calcular_ahorro_mensual_estimado(self, factura: FacturaParseadaDTO) -> float | None:
        """Proyecta a 30 días el cargo explícito de exceso, solo si también se verifica exceso medido."""
        excede_punta = (
            factura.potencia_contratada_punta_kw is not None
            and factura.potencia_registrada_punta_kw is not None
            and factura.potencia_registrada_punta_kw > factura.potencia_contratada_punta_kw
        )
        excede_fuera_punta = (
            factura.potencia_contratada_fuera_punta_kw is not None
            and factura.potencia_registrada_fuera_punta_kw is not None
            and factura.potencia_registrada_fuera_punta_kw > factura.potencia_contratada_fuera_punta_kw
        )
        dias = factura.dias_facturados
        recargo = factura.recargo_exceso_potencia_ars
        if not (excede_punta or excede_fuera_punta) or recargo is None or dias is None or dias <= 0:
            return None
        return recargo * 30 / dias

    def _construir_resumen(
        self,
        factura: FacturaParseadaDTO,
        total_recargos: float | None,
        compensacion_kvar: float | None,
        ahorro_mensual: float | None,
    ) -> str:
        resumen = (
            f"Diagnóstico de factura de {factura.distribuidora}"
            + (f" correspondiente al período {factura.periodo}" if factura.periodo else "")
            + ". "
        )

        if total_recargos is not None:
            resumen += (
                f"Se identifican recargos por un total de ${total_recargos:,.2f}. "
                "Este importe no representa un ahorro garantizado."
            )
        else:
            resumen += "No hay información suficiente para identificar recargos económicos."

        if compensacion_kvar is not None:
            resumen += f" La compensación reactiva teórica estimada es de {compensacion_kvar:.2f} kVAr."

        if ahorro_mensual is not None:
            resumen += (
                f" El ahorro mensual potencial estimado por exceso de potencia es de ${ahorro_mensual:,.2f}, "
                "normalizado a 30 días; no es un ahorro garantizado."
            )

        return resumen
