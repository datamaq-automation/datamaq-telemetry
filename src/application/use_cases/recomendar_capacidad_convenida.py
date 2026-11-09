"""src/application/use_cases/recomendar_capacidad_convenida.py — Caso de uso del recomendador determinista de CSC."""

from collections.abc import Sequence
from decimal import Decimal

from src.application.dtos.analitica_dto import OptimizacionCSCResponseDTO
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.factura_distribuidora import FacturaDistribuidora
from src.domain.telemetria.ports import (
    RepositorioFacturasDistribuidoraPort,
    RepositorioOrganizacionesPort,
)
from src.domain.telemetria.servicios.calculo_potencia_estrategias import (
    EstrategiaEdelapT5M12,
    EstrategiaEdesurT3MT,
)
from src.domain.telemetria.value_objects import (
    DistribuidoraElectrica,
    EsquemaPotencia,
    TipoNodoUnifilar,
)

_DESCARGO_LEGAL = (
    "Escenario Técnico Sugerido (Informativo). La presente estimación es un cálculo "
    "referencial basado en el historial de facturación y no constituye una recomendación "
    "contractual vinculante. Todo cambio de Capacidad de Suministro Convenida (CSC) debe ser "
    "evaluado y gestionado por el titular ante la distribuidora concesionaria conforme a las "
    "reglamentaciones del ENRE y los procedimientos comerciales vigentes."
)


class RecomendarCapacidadConvenidaUseCase:
    """Calcula la Capacidad de Suministro Convenida óptima mediante solución cerrada determinista."""

    def __init__(
        self,
        repo_facturas: RepositorioFacturasDistribuidoraPort,
        repo_organizaciones: RepositorioOrganizacionesPort,
    ) -> None:
        self._repo_facturas = repo_facturas
        self._repo_org = repo_organizaciones

    def ejecutar(self, planta_id: str) -> OptimizacionCSCResponseDTO:
        planta = self._repo_org.obtener_planta_por_id(planta_id)
        if not planta:
            raise PlantaNoEncontradaError(f"Planta {planta_id} no encontrada.")

        nodos = self._repo_org.obtener_nodos_unifilar(planta_id)
        acometida = next((n for n in nodos if n.tipo == TipoNodoUnifilar.ACOMETIDA), None)

        facturas = self._repo_facturas.listar_por_planta(planta_id)
        distribuidora = getattr(acometida, "distribuidora", None) or (
            facturas[0].distribuidora if facturas else DistribuidoraElectrica.EDESUR.value
        )
        esquema = getattr(acometida, "esquema_potencia", None) or (
            EsquemaPotencia.CAPACIDAD_UNICA.value
            if distribuidora == DistribuidoraElectrica.EDESUR.value
            else EsquemaPotencia.POR_FRANJA.value
        )

        if not facturas:
            csc_actual = float(
                getattr(acometida, "capacidad_convenida_kw", None)
                or getattr(acometida, "potencia_contratada_punta_kw", None)
                or 848.40
            )
            return OptimizacionCSCResponseDTO(
                planta_id=planta_id,
                distribuidora=distribuidora,
                esquema_potencia=esquema,
                csc_actual_kw=csc_actual,
                csc_recomendada_kw=csc_actual,
                ahorro_anual_estimado_ars=0.0,
                costo_actual_anual_ars=0.0,
                costo_optimizado_anual_ars=0.0,
                meses_analizados=0,
                cuantil_utilizado=0.3333,
                descargo_legal=_DESCARGO_LEGAL,
            )

        if esquema == EsquemaPotencia.CAPACIDAD_UNICA.value:
            return self._optimizar_capacidad_unica(planta_id, distribuidora, esquema, acometida, facturas)
        return self._optimizar_por_franja(planta_id, distribuidora, esquema, acometida, facturas)

    @staticmethod
    def _extraer_datos_meses_capacidad_unica(
        facturas: Sequence[FacturaDistribuidora],
    ) -> list[tuple[float, float, float]]:
        datos = []
        for f in facturas:
            adq = float(f.adquirida_kw)
            csc_f = float(f.csc_kw)
            rec_ars = float(f.recargo_exceso_ars)
            exceso = max(0.0, adq - csc_f)

            if rec_ars > 0.0 and exceso > 0.0:
                p_csc = rec_ars / (1.5 * exceso)
            else:
                p_csc = float(f.cargos_potencia_ars) / max(1.0, csc_f + adq)
            p_adq = max(0.0, (float(f.cargos_potencia_ars) - csc_f * p_csc) / max(1.0, adq))
            datos.append((adq, p_csc, p_adq))
        return datos

    @staticmethod
    def _calcular_costo_anual_edesur(c_val: float, datos_meses: list[tuple[float, float, float]]) -> float:
        total = Decimal("0.00")
        est = EstrategiaEdesurT3MT(csc_kw=Decimal(str(c_val)))
        for adq, p_csc, p_adq in datos_meses:
            res = est.calcular(
                adquirida_punta_kw=Decimal(str(adq)),
                adquirida_fuera_punta_kw=Decimal(str(adq)),
                precio_base=Decimal(str(round(p_csc, 2))),
                precio_adquirida=Decimal(str(round(p_adq, 2))),
            )
            total += res.costo_potencia_ars
        return float(total)

    def _optimizar_capacidad_unica(
        self,
        planta_id: str,
        distribuidora: str,
        esquema: str,
        acometida: object | None,
        facturas: Sequence[FacturaDistribuidora],
    ) -> OptimizacionCSCResponseDTO:
        csc_actual = float(
            getattr(acometida, "capacidad_convenida_kw", None)
            or getattr(acometida, "potencia_contratada_punta_kw", None)
            or float(facturas[0].csc_kw)
        )

        datos_meses = self._extraer_datos_meses_capacidad_unica(facturas)

        # Cuantil ponderado q = 1 - 1/k = 1/3 (k = 1.5)
        datos_ordenados = sorted(datos_meses, key=lambda x: x[0])
        peso_total = sum(d[1] for d in datos_ordenados)
        peso_acum = 0.0
        c_cuantil = datos_ordenados[0][0]
        for adq, p_csc, _ in datos_ordenados:
            peso_acum += p_csc
            if peso_total > 0 and (peso_acum / peso_total) >= (1.0 / 3.0):
                c_cuantil = adq
                break

        # Búsqueda fina alrededor del cuantil ponderado para minimizar el costo anual real
        min_c = min(d[0] for d in datos_meses)
        max_c = max(d[0] for d in datos_meses)
        candidatos = {round(min_c, 1), round(max_c, 1), round(c_cuantil, 1), round(csc_actual, 1)}
        for d in datos_meses:
            candidatos.add(round(d[0], 1))

        mejor_c = c_cuantil
        mejor_costo = self._calcular_costo_anual_edesur(mejor_c, datos_meses)
        for c in candidatos:
            costo_c = self._calcular_costo_anual_edesur(c, datos_meses)
            if costo_c < mejor_costo:
                mejor_costo = costo_c
                mejor_c = c

        costo_actual = self._calcular_costo_anual_edesur(csc_actual, datos_meses)
        ahorro = max(0.0, round(costo_actual - mejor_costo, 2))

        return OptimizacionCSCResponseDTO(
            planta_id=planta_id,
            distribuidora=distribuidora,
            esquema_potencia=esquema,
            csc_actual_kw=round(csc_actual, 2),
            csc_recomendada_kw=round(mejor_c, 2),
            ahorro_anual_estimado_ars=ahorro,
            costo_actual_anual_ars=round(costo_actual, 2),
            costo_optimizado_anual_ars=round(mejor_costo, 2),
            meses_analizados=len(facturas),
            cuantil_utilizado=0.3333,
            descargo_legal=_DESCARGO_LEGAL,
        )

    def _optimizar_por_franja(
        self,
        planta_id: str,
        distribuidora: str,
        esquema: str,
        acometida: object | None,
        facturas: Sequence[FacturaDistribuidora],
    ) -> OptimizacionCSCResponseDTO:
        cp_act = float(getattr(acometida, "potencia_contratada_punta_kw", None) or 800.0)
        cfp_act = float(getattr(acometida, "potencia_contratada_fuera_punta_kw", None) or 850.0)

        dp_vals = [float(f.adquirida_kw) for f in facturas]
        dfp_vals = [float(f.adquirida_kw) for f in facturas]
        p_base = float(facturas[0].cargos_potencia_ars) / max(1.0, cp_act + cfp_act)

        # Cuantil 1/3
        dp_sorted = sorted(dp_vals)
        dfp_sorted = sorted(dfp_vals)
        idx_q = max(0, int(len(dp_sorted) * (1.0 / 3.0)))
        cp_opt = dp_sorted[idx_q]
        cfp_opt = dfp_sorted[idx_q]

        def _costo_franja(cp: float, cfp: float) -> float:
            total = Decimal("0.00")
            est = EstrategiaEdelapT5M12(
                contratada_punta_kw=Decimal(str(cp)),
                contratada_fuera_punta_kw=Decimal(str(cfp)),
            )
            for dp, dfp in zip(dp_vals, dfp_vals, strict=False):
                res = est.calcular(
                    adquirida_punta_kw=Decimal(str(dp)),
                    adquirida_fuera_punta_kw=Decimal(str(dfp)),
                    precio_base=Decimal(str(round(p_base, 2))),
                )
                total += res.costo_potencia_ars
            return float(total)

        costo_act = _costo_franja(cp_act, cfp_act)
        costo_opt = _costo_franja(cp_opt, cfp_opt)
        ahorro = max(0.0, round(costo_act - costo_opt, 2))

        return OptimizacionCSCResponseDTO(
            planta_id=planta_id,
            distribuidora=distribuidora,
            esquema_potencia=esquema,
            csc_actual_kw=round(max(cp_act, cfp_act), 2),
            csc_recomendada_kw=round(max(cp_opt, cfp_opt), 2),
            csc_recomendada_punta_kw=round(cp_opt, 2),
            csc_recomendada_fuera_punta_kw=round(cfp_opt, 2),
            ahorro_anual_estimado_ars=ahorro,
            costo_actual_anual_ars=round(costo_act, 2),
            costo_optimizado_anual_ars=round(costo_opt, 2),
            meses_analizados=len(facturas),
            cuantil_utilizado=0.3333,
            descargo_legal=_DESCARGO_LEGAL,
        )
