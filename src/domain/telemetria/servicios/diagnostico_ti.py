"""src/domain/telemetria/servicios/diagnostico_ti.py.

Servicio de dominio para diagnóstico de orden de fases e inversión de TI."""

from __future__ import annotations

import math
from dataclasses import dataclass

from src.domain.telemetria.value_objects import CandidatoTI, MedicionFase, RotacionFasorial


@dataclass
class DiagnosticoTIService:
    """Servicio de dominio: diagnóstico de configuración de Transformadores de Intensidad.

    Rankea candidatos de orden de fases e inversión usando coherencia fasorial.
    Métodos puros (sin estado, sin dependencia de infraestructura).
    """

    @staticmethod
    def calcular_s_teorica(p: float, q: float) -> float:
        """Potencia aparente teórica: S = √(P² + Q²)."""
        if p is None or q is None:
            return 0.0
        return math.sqrt(p**2 + q**2)

    @staticmethod
    def calcular_fp_teorico(p: float, s: float) -> float:
        """Factor de potencia teórico: FP = P/S."""
        if s == 0 or p is None:
            return 0.0
        return min(1.0, abs(p) / s)

    @staticmethod
    def error_coherencia_s(p: float, q: float, s_medida: float) -> float:
        """Error % entre S medida y S teórica = √(P²+Q²)."""
        s_teorica = DiagnosticoTIService.calcular_s_teorica(p, q)
        if s_teorica == 0:
            return 0.0
        return 100.0 * abs(s_medida - s_teorica) / s_teorica

    @staticmethod
    def error_coherencia_fp(p: float, s: float, fp_medida: float) -> float:
        """Error % entre FP medida y FP teórico = P/S."""
        fp_teorico = DiagnosticoTIService.calcular_fp_teorico(p, s)
        if fp_medida == 0 and fp_teorico == 0:
            return 0.0
        if fp_teorico == 0:
            return 100.0
        return 100.0 * abs(fp_medida - fp_teorico)

    @staticmethod
    def aplicar_transformacion_ti(
        med_r: MedicionFase,
        med_s: MedicionFase,
        med_t: MedicionFase,
        orden: tuple[str, ...],
        invertido: bool,
    ) -> dict[str, MedicionFase]:
        """Aplica transformación de orden/polaridad a mediciones de fase.

        Delegado a RotacionFasorial para centralizar lógica fasorial.
        """
        rotacion = RotacionFasorial(asociacion_tension_corriente=orden, polaridad_ti=invertido)
        mediciones_map = {"R": med_r, "S": med_s, "T": med_t}

        resultado: dict[str, MedicionFase] = {}
        for i, fase_original in enumerate(orden):
            med_orig = mediciones_map[fase_original]
            med_rotada = rotacion.aplicar_a_fase(med_orig, i)
            fase_nueva = chr(ord("R") + i)
            resultado[fase_nueva] = med_rotada

        return resultado

    @staticmethod
    def _calcular_errores_para_candidato(
        registros: list[dict], orden: tuple[str, ...], invertido: bool
    ) -> tuple[float, float, list[int], int, int]:
        """Calcula errores promedio, signos de Q y conteo de muestras con P negativa."""
        errs_s, errs_fp, q_signs = [], [], []
        p_neg_count = 0
        total_p_evaluadas = 0

        for reg in registros:
            meds = (
                MedicionFase(p=reg.get("p_r"), q=reg.get("q_r"), s=reg.get("s_r"), fp=reg.get("fp_r")),
                MedicionFase(p=reg.get("p_s"), q=reg.get("q_s"), s=reg.get("s_s"), fp=reg.get("fp_s")),
                MedicionFase(p=reg.get("p_t"), q=reg.get("q_t"), s=reg.get("s_t"), fp=reg.get("fp_t")),
            )
            transformadas = DiagnosticoTIService.aplicar_transformacion_ti(meds[0], meds[1], meds[2], orden, invertido)
            for med in transformadas.values():
                if med.p is not None:
                    total_p_evaluadas += 1
                    if med.p < -10.0:
                        p_neg_count += 1
                if med.p is not None and med.q is not None and med.s is not None:
                    err = DiagnosticoTIService.error_coherencia_s(med.p, med.q, med.s)
                    if not math.isnan(err):
                        errs_s.append(err)
                if med.p is not None and med.s is not None and med.fp is not None:
                    err = DiagnosticoTIService.error_coherencia_fp(med.p, med.s, med.fp)
                    if not math.isnan(err):
                        errs_fp.append(err)
                if med.q is not None:
                    q_signs.append(1 if med.q > 0 else -1 if med.q < 0 else 0)

        err_s_prom = sum(errs_s) / len(errs_s) if errs_s else 0.0
        err_fp_prom = sum(errs_fp) / len(errs_fp) if errs_fp else 0.0
        return err_s_prom, err_fp_prom, q_signs, p_neg_count, total_p_evaluadas

    @staticmethod
    def rankear_candidatos(
        registros: list[dict],
        fases_con_ti: tuple[str, ...],
        es_consumo: bool = True,
    ) -> list[CandidatoTI]:
        """Rankea candidatos según coherencia fasorial promedio y viabilidad física de potencia activa."""
        ordenes = [("R", "S", "T"), ("S", "R", "T"), ("R", "T", "S")]
        if len(fases_con_ti) == 2:
            ordenes = [o for o in ordenes if o[0] in fases_con_ti and o[1] in fases_con_ti]

        candidatos: list[CandidatoTI] = []
        for orden in ordenes:
            for invertido in [False, True]:
                err_s_prom, err_fp_prom, q_signs, p_neg_count, total_p = (
                    DiagnosticoTIService._calcular_errores_para_candidato(registros, orden, invertido)
                )
                if err_s_prom or err_fp_prom or q_signs or total_p:
                    base_score = max(0.0, 100.0 - (0.7 * err_s_prom + 0.3 * err_fp_prom)) / 100.0
                    p_neg_ratio = (p_neg_count / total_p) if total_p > 0 else 0.0
                    if es_consumo and p_neg_ratio > 0.0:
                        # Penalización física: instalaciones de consumo no pueden tener P < 0
                        factor_penalizacion = max(0.0, 1.0 - (p_neg_ratio * 0.95))
                        score = round(base_score * factor_penalizacion, 4)
                    else:
                        score = round(base_score, 4)

                    q_sign_mode = max(q_signs, key=q_signs.count) if q_signs else 0
                    q_coherencia_str = (
                        "Q positiva (inductivo)"
                        if q_sign_mode > 0
                        else "Q negativa (capacitivo)"
                        if q_sign_mode < 0
                        else "Q ≈ 0"
                    )
                    justificacion = f"Error S: {err_s_prom:.1f}%, Error FP: {err_fp_prom:.1f}%, {q_coherencia_str}"
                    if es_consumo and p_neg_ratio > 0.05:
                        justificacion += f", Inviable: P negativa ({p_neg_ratio:.0%})"
                    candidatos.append(CandidatoTI(orden, invertido, score, justificacion))
        return sorted(candidatos, key=lambda c: c.score, reverse=True)
