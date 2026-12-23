"""src/domain/sgc/validador_metrologico.py — Detector automático de no conformidades metrológicas SGC-3 (#335)."""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.sgc.value_objects import NoConformidadMetrologica, SeveridadNoConformidad
from src.domain.telemetria.entities import LecturaInstantanea, MedicionFase
from src.domain.telemetria.servicios.analizador_fasorial import (
    AnalizadorFasorialService,
    DiagnosticoFasorialRed,
    EvaluacionRotacionFase,
)
from src.domain.telemetria.servicios.evaluador_anomalias_fases import EvaluadorAnomaliasFasesService
from src.domain.telemetria.textos_alerta import sin_aviso

UMBRAL_CORRIENTE_MARCHA_A = 1.0
UMBRAL_FP_ANORMAL = 0.50
UMBRAL_THD_I_SATURACION_PCT = 30.0


@dataclass(frozen=True)
class ReporteValidacionMetrologica:
    """Resultado inmutable de la validación metrológica en prueba en seco (ISO 9001 §8.7)."""

    dispositivo_id: str
    conforme: bool
    no_conformidades: tuple[NoConformidadMetrologica, ...]
    diagnostico_fasorial: DiagnosticoFasorialRed
    alertas_anomalias_fases: tuple[str, ...]
    resumen_tecnico: str


class ValidadorMetrologicoService:
    """Servicio de dominio puro que compone AnalizadorFasorialService y EvaluadorAnomaliasFasesService."""

    @classmethod
    def validar_lectura(
        cls,
        lectura: LecturaInstantanea,
        *,
        tiene_generacion_solar: bool = False,
        carga_resistiva: bool = False,
        fases_con_ti: list[str] | set[str] | None = None,
    ) -> ReporteValidacionMetrologica:
        """Evalúa una lectura instantánea en puesta en servicio y retorna no conformidades con sugerencia."""
        diag_fasorial = AnalizadorFasorialService.diagnosticar_lectura(
            lectura.dispositivo_id,
            lectura,
            fases_con_ti=fases_con_ti,
        )
        fases_vigiladas = _resolver_fases_vigiladas(fases_con_ti)

        fases_medicion: tuple[tuple[str, MedicionFase, EvaluacionRotacionFase], ...] = (
            ("R", lectura.fase_r, diag_fasorial.fase_r),
            ("S", lectura.fase_s, diag_fasorial.fase_s),
            ("T", lectura.fase_t, diag_fasorial.fase_t),
        )

        no_conformidades: list[NoConformidadMetrologica] = []
        for nombre_fase, medicion, eval_fasorial in fases_medicion:
            if nombre_fase not in fases_vigiladas:
                continue
            no_conformidades.extend(
                cls._evaluar_fase(
                    nombre_fase=nombre_fase,
                    medicion=medicion,
                    eval_fasorial=eval_fasorial,
                    tiene_generacion_solar=tiene_generacion_solar,
                    carga_resistiva=carga_resistiva,
                )
            )

        alertas_anomalias = cls._recolectar_alertas_anomalias(
            lectura=lectura,
            tiene_generacion_solar=tiene_generacion_solar,
            fases_con_ti=fases_con_ti,
        )

        conforme = len(no_conformidades) == 0
        resumen = (
            "Validación metrológica CONFORME sin no conformidades abiertas."
            if conforme
            else f"Se detectaron {len(no_conformidades)} no conformidad(es) metrológica(s) en prueba en seco."
        )
        return ReporteValidacionMetrologica(
            dispositivo_id=lectura.dispositivo_id,
            conforme=conforme,
            no_conformidades=tuple(no_conformidades),
            diagnostico_fasorial=diag_fasorial,
            alertas_anomalias_fases=alertas_anomalias,
            resumen_tecnico=resumen,
        )

    @staticmethod
    def _evaluar_fase(
        *,
        nombre_fase: str,
        medicion: MedicionFase,
        eval_fasorial: EvaluacionRotacionFase,
        tiene_generacion_solar: bool,
        carga_resistiva: bool,
    ) -> list[NoConformidadMetrologica]:
        hallazgos: list[NoConformidadMetrologica] = []
        corriente_a = medicion.corriente.amperios if medicion.corriente else None
        en_marcha = corriente_a is None or abs(corriente_a) >= UMBRAL_CORRIENTE_MARCHA_A

        p_w = medicion.potencia_activa.vatios if medicion.potencia_activa else None
        if p_w is not None and p_w < 0.0 and not tiene_generacion_solar:
            sugerencia = (
                f"Invertir orientación K->L del TI en fase {nombre_fase} o activar "
                f"ct_fases_invertidas para '{nombre_fase}'."
            )
            if eval_fasorial.rotacion_optima_sugerida:
                sugerencia = f"{sugerencia} (Análisis fasorial sugiere: {eval_fasorial.rotacion_optima_sugerida})."
            hallazgos.append(
                NoConformidadMetrologica(
                    codigo=f"NC-FASE-INVERTIDA-{nombre_fase}",
                    descripcion=(
                        f"Fase {nombre_fase} registra potencia activa negativa ({p_w:.1f} W) "
                        "sin generación solar declarada."
                    ),
                    sugerencia_correctiva=sugerencia,
                    severidad=SeveridadNoConformidad.CRITICA,
                    fase_afectada=nombre_fase,
                )
            )

        fp = medicion.factor_potencia.valor if medicion.factor_potencia else None
        if en_marcha and fp is not None and abs(fp) < UMBRAL_FP_ANORMAL:
            rotacion_txt = eval_fasorial.rotacion_optima_sugerida or "revisar emparejamiento tensión/corriente"
            hallazgos.append(
                NoConformidadMetrologica(
                    codigo=f"NC-FP-DESFASADO-{nombre_fase}",
                    descripcion=(
                        f"Fase {nombre_fase} con factor de potencia anormal ({fp:.2f} < {UMBRAL_FP_ANORMAL:.2f}) "
                        "en marcha normal."
                    ),
                    sugerencia_correctiva=(
                        f"Verificar cruce o rotación incorrecta de fases en fase {nombre_fase}; "
                        f"corrección fasorial sugerida: {rotacion_txt}."
                    ),
                    severidad=SeveridadNoConformidad.CRITICA,
                    fase_afectada=nombre_fase,
                )
            )

        thd_i = medicion.thd_i_porcentaje if medicion.thd_i_porcentaje is not None else medicion.thd_i_pct
        if carga_resistiva and thd_i is not None and thd_i > UMBRAL_THD_I_SATURACION_PCT:
            hallazgos.append(
                NoConformidadMetrologica(
                    codigo=f"NC-THD-I-SATURACION-{nombre_fase}",
                    descripcion=(
                        f"Fase {nombre_fase} presenta THD_I={thd_i:.1f}% (> {UMBRAL_THD_I_SATURACION_PCT:.0f}%) "
                        "sobre carga puramente resistiva."
                    ),
                    sugerencia_correctiva=(
                        f"Inspeccionar saturación del núcleo TI o ruido por inducción en fase {nombre_fase}; "
                        "verificar relación ct_ratio, ajuste de borne secundario y apantallamiento."
                    ),
                    severidad=SeveridadNoConformidad.MAYOR,
                    fase_afectada=nombre_fase,
                )
            )

        return hallazgos

    @staticmethod
    def _recolectar_alertas_anomalias(
        *,
        lectura: LecturaInstantanea,
        tiene_generacion_solar: bool,
        fases_con_ti: list[str] | set[str] | None,
    ) -> tuple[str, ...]:
        tipo_inst = "SOLAR" if tiene_generacion_solar else "CONSUMO"
        mensajes: list[str] = []
        for alerta in EvaluadorAnomaliasFasesService.evaluar_alerta_cruce_ti(
            lectura.dispositivo_id,
            lectura,
            tipo_instalacion=tipo_inst,
            fases_con_ti=fases_con_ti,
        ):
            mensajes.append(sin_aviso(alerta.mensaje))
        alerta_sec = EvaluadorAnomaliasFasesService.evaluar_alerta_secuencia_fases(
            lectura.dispositivo_id,
            lectura,
        )
        if alerta_sec is not None:
            mensajes.append(sin_aviso(alerta_sec.mensaje))
        return tuple(mensajes)


def _resolver_fases_vigiladas(fases_con_ti: list[str] | set[str] | tuple[str, ...] | None) -> set[str]:
    if not fases_con_ti:
        return {"R", "S", "T"}
    limpias = {f.strip().upper() for f in fases_con_ti if f.strip().upper() in {"R", "S", "T"}}
    return limpias or {"R", "S", "T"}
