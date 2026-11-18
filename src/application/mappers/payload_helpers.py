# src/application/mappers/payload_helpers.py
"""Helpers for power/THD extraction used by payload parsers."""

from typing import Any

# acotar_payload_bruto no se usa aquí; import eliminado para pasar ruff
from src.domain.telemetria.entities import MedicionFase
from src.domain.telemetria.services import CalculadoraPotenciaService


def _primer_no_nulo(d: dict[str, Any], *claves: str) -> Any:
    for c in claves:
        if d.get(c) is not None:
            return d[c]
    return None


def _filtrar_fases(
    fase_r: MedicionFase,
    fase_s: MedicionFase,
    fase_t: MedicionFase,
    fases_con_ti: set[str] | list[str] | tuple[str, ...] | None = None,
) -> list[MedicionFase]:
    if fases_con_ti is None:
        return [fase_r, fase_s, fase_t]
    permitidas = {str(f).strip().upper() for f in fases_con_ti if str(f).strip()}
    res: list[MedicionFase] = []
    if "R" in permitidas:
        res.append(fase_r)
    if "S" in permitidas:
        res.append(fase_s)
    if "T" in permitidas:
        res.append(fase_t)
    return res


def _extraer_potencia_activa_total(
    total_data: dict[str, Any],
    fase_r: MedicionFase,
    fase_s: MedicionFase,
    fase_t: MedicionFase,
    has_phases_dict: bool,
    fases_con_ti: set[str] | list[str] | tuple[str, ...] | None = None,
) -> float | None:
    p_tot = _primer_no_nulo(
        total_data,
        "net_active_power_W",
        "m_p_tot",
        "total_active_power",
        "p_tot",
        "P_tot",
    )
    if p_tot is None and not has_phases_dict:
        p_tot = total_data.get("p")
    if p_tot is None:
        fases = _filtrar_fases(fase_r, fase_s, fase_t, fases_con_ti)
        p_vals = [f.potencia_activa.vatios for f in fases if f.potencia_activa is not None]
        if p_vals:
            p_tot = sum(p_vals)
    return float(p_tot) if p_tot is not None else None


def _extraer_potencia_reactiva_total(
    total_data: dict[str, Any],
    fase_r: MedicionFase,
    fase_s: MedicionFase,
    fase_t: MedicionFase,
    has_phases_dict: bool,
    fases_con_ti: set[str] | list[str] | tuple[str, ...] | None = None,
) -> float | None:
    q_tot = _primer_no_nulo(
        total_data,
        "net_reactive_power_VAR",
        "m_q_tot",
        "total_reactive_power",
        "q_tot",
        "Q_tot",
    )
    if q_tot is None and not has_phases_dict:
        q_tot = total_data.get("q")
    if q_tot is None:
        fases = _filtrar_fases(fase_r, fase_s, fase_t, fases_con_ti)
        q_vals = [f.potencia_reactiva.var for f in fases if f.potencia_reactiva is not None]
        if q_vals:
            q_tot = sum(q_vals)
    return float(q_tot) if q_tot is not None else None


def _extraer_potencia_aparente_total(
    total_data: dict[str, Any],
    fase_r: MedicionFase,
    fase_s: MedicionFase,
    fase_t: MedicionFase,
    has_phases_dict: bool,
    fases_con_ti: set[str] | list[str] | tuple[str, ...] | None = None,
) -> float | None:
    s_tot = _primer_no_nulo(
        total_data,
        "net_apparent_power_VA",
        "m_s_tot",
        "total_apparent_power",
        "s_tot",
        "S_tot",
    )
    if s_tot is None and not has_phases_dict:
        s_tot = total_data.get("s")
    if s_tot is None:
        fases = _filtrar_fases(fase_r, fase_s, fase_t, fases_con_ti)
        s_tot = CalculadoraPotenciaService.calcular_potencia_aparente_total(
            *(f.potencia_aparente.va if f.potencia_aparente is not None else None for f in fases)
        )
    return float(s_tot) if s_tot is not None else None


def _extraer_fp_total(
    total_data: dict[str, Any],
    p_tot: float | None,
    s_tot: float | None,
    has_phases_dict: bool,
) -> float | None:
    fp_tot = _primer_no_nulo(
        total_data,
        "power_factor",
        "m_pf_tot",
        "total_power_factor",
        "fp_tot",
        "pf_tot",
    )
    if fp_tot is None and not has_phases_dict:
        fp_tot = _primer_no_nulo(total_data, "fp", "pf")
    if fp_tot is None:
        fp_tot = CalculadoraPotenciaService.calcular_factor_potencia(
            float(p_tot) if p_tot is not None else None,
            float(s_tot) if s_tot is not None else None,
        )
    return float(fp_tot) if fp_tot is not None else None


def _calcular_totales_potencia(
    total_data: dict[str, Any],
    fase_r: MedicionFase,
    fase_s: MedicionFase,
    fase_t: MedicionFase,
    has_phases_dict: bool,
    fases_con_ti: set[str] | list[str] | tuple[str, ...] | None = None,
) -> tuple[float | None, float | None, float | None, float | None]:
    p_tot = _extraer_potencia_activa_total(total_data, fase_r, fase_s, fase_t, has_phases_dict, fases_con_ti)
    q_tot = _extraer_potencia_reactiva_total(total_data, fase_r, fase_s, fase_t, has_phases_dict, fases_con_ti)
    s_tot = _extraer_potencia_aparente_total(total_data, fase_r, fase_s, fase_t, has_phases_dict, fases_con_ti)
    fp_tot = _extraer_fp_total(total_data, p_tot, s_tot, has_phases_dict)
    return p_tot, q_tot, s_tot, fp_tot


def _calcular_totales_thd(
    total_data: dict[str, Any],
    payload: dict[str, Any],
    fase_r: MedicionFase,
    fase_s: MedicionFase,
    fase_t: MedicionFase,
) -> tuple[float | None, float | None]:
    thd_v_prom = (
        total_data.get("thd_v_promedio_pct")
        or total_data.get("thd_v_promedio")
        or total_data.get("thd_v_avg")
        or total_data.get("thdv_avg")
        or payload.get("thd_v_promedio_pct")
        or payload.get("thd_v_avg")
    )
    if thd_v_prom is None:
        thd_v_vals = [f.thd_v_porcentaje for f in (fase_r, fase_s, fase_t) if f.thd_v_porcentaje is not None]
        if thd_v_vals:
            thd_v_prom = sum(thd_v_vals) / len(thd_v_vals)

    thd_i_tot = (
        total_data.get("thd_i_total_pct")
        or total_data.get("thd_i_total")
        or total_data.get("thd_i_tot")
        or total_data.get("thdi_tot")
        or payload.get("thd_i_total_pct")
        or payload.get("thd_i_tot")
    )
    if thd_i_tot is None:
        thd_i_vals = [f.thd_i_porcentaje for f in (fase_r, fase_s, fase_t) if f.thd_i_porcentaje is not None]
        if thd_i_vals:
            thd_i_tot = sum(thd_i_vals) / len(thd_i_vals)

    return (
        round(float(thd_v_prom), 2) if thd_v_prom is not None else None,
        round(float(thd_i_tot), 2) if thd_i_tot is not None else None,
    )
