
import math

from src.application.dtos.factura_dtos import (
    DiagnosticoFacturaDTO,
    FacturaParseadaDTO,
)


class GenerarDiagnosticoFacturaUseCase:
    """Genera un diagnÃ³stico tÃ©cnico y econÃ³mico sin persistir informaciÃ³n."""

    COS_PHI_OBJETIVO = 0.98
    UMBRAL_COS_PHI = 0.95

    def ejecutar(self, factura: FacturaParseadaDTO) -> DiagnosticoFacturaDTO:
        recomendaciones: list[str] = []
        parametros: dict[str, float | str | None] = {
            "distribuidora": factura.distribuidora,
            "periodo": factura.periodo,
            "potenciaContratadaPuntaKw": factura.potencia_contratada_punta_kw,
            "potenciaContratadaFueraPuntaKw": factura.potencia_contratada_fuera_punta_kw,
            "potenciaRegistradaPuntaKw": factura.potencia_registrada_punta_kw,
            "potenciaRegistradaFueraPuntaKw": factura.potencia_registrada_fuera_punta_kw,
        }

        if (
            factura.potencia_contratada_punta_kw is not None
            and factura.potencia_registrada_punta_kw is not None
            and factura.potencia_registrada_punta_kw > factura.potencia_contratada_punta_kw
        ):
            recomendaciones.append(
                "La potencia registrada en punta supera la contratada. "
                "Conviene evaluar un ajuste de potencia contratada y revisar "
                "la simultaneidad de las cargas."
            )
        elif (
            factura.potencia_contratada_punta_kw is not None
            and factura.potencia_registrada_punta_kw is not None
        ):
            recomendaciones.append(
                "La potencia registrada en punta no supera la potencia contratada."
            )

        if (
            factura.potencia_contratada_fuera_punta_kw is not None
            and factura.potencia_registrada_fuera_punta_kw is not None
            and factura.potencia_registrada_fuera_punta_kw
            > factura.potencia_contratada_fuera_punta_kw
        ):
            recomendaciones.append(
                "La potencia registrada fuera de punta supera la contratada. "
                "Se recomienda revisar el perfil de demanda."
            )

        cos_phi = factura.cos_phi
        potencia_activa_kw = factura.potencia_maxima_registrada_kw

        compensacion_kvar = None

        if cos_phi is not None:
            if not 0 < cos_phi <= 1:
                raise ValueError(
                    "El coseno phi debe ser mayor que 0 y menor o igual a 1."
                )

            if cos_phi < self.UMBRAL_COS_PHI:
                recomendaciones.append(
                    "El factor de potencia estÃ¡ por debajo de 0,95. "
                    "Se recomienda evaluar compensaciÃ³n de energÃ­a reactiva "
                    "mediante un banco automÃ¡tico de capacitores."
                )
            else:
                recomendaciones.append(
                    "El factor de potencia informado cumple el umbral de 0,95."
                )

            if potencia_activa_kw is not None and cos_phi < self.COS_PHI_OBJETIVO:
                tangente_actual = math.tan(math.acos(cos_phi))
                tangente_objetivo = math.tan(math.acos(self.COS_PHI_OBJETIVO))
                compensacion_kvar = max(
                    0.0,
                    potencia_activa_kw * (tangente_actual - tangente_objetivo),
                )

        else:
            recomendaciones.append(
                "La factura no aporta un coseno phi identificable. "
                "Se necesita ese dato para dimensionar la compensaciÃ³n reactiva."
            )

        recargos = [
            valor
            for valor in (
                factura.recargo_reactiva_ars,
                factura.recargo_exceso_potencia_ars,
            )
            if valor is not None
        ]

        total_recargos = sum(recargos) if recargos else None

        if total_recargos is not None:
            parametros["recargosIdentificadosArs"] = total_recargos

        resumen = (
            f"DiagnÃ³stico de factura de {factura.distribuidora}"
            + (
                f" correspondiente al perÃ­odo {factura.periodo}"
                if factura.periodo
                else ""
            )
            + ". "
        )

        if total_recargos is not None:
            resumen += (
                f"Se identifican recargos por un total de ${total_recargos:,.2f}. "
                "Este importe no representa un ahorro garantizado."
            )
        else:
            resumen += (
                "No hay informaciÃ³n suficiente para identificar "
                "recargos econÃ³micos."
            )

        if compensacion_kvar is not None:
            resumen += (
                f" La compensaciÃ³n reactiva teÃ³rica estimada es de "
                f"{compensacion_kvar:.2f} kVAr."
            )

        if not recomendaciones:
            recomendaciones.append(
                "Se necesitan mÃ¡s datos de potencia y energÃ­a "
                "para emitir recomendaciones especÃ­ficas."
            )

        return DiagnosticoFacturaDTO(
            resumen_ejecutivo=resumen,
            parametros_tecnicos=parametros,
            recomendaciones=recomendaciones,
            cos_phi_actual=cos_phi,
            potencia_reactiva_compensacion_kvar=compensacion_kvar,
            ahorro_mensual_estimado_ars=None,
        )
