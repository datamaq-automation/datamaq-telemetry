"""src/application/mappers/fase_parser.py."""

import ipaddress
import math
from datetime import datetime, timezone
from typing import Any

from src.domain.telemetria.entities import MedicionFase
from src.domain.telemetria.services import CalculadoraPotenciaService
from src.domain.telemetria.value_objects import (
    Corriente,
    FactorPotencia,
    PotenciaActiva,
    PotenciaAparente,
    PotenciaReactiva,
    Tension,
)

_METRICA_ALIASES: dict[str, list[str]] = {
    "v": ["voltage_V", "m_v", "voltage", "v", "V"],
    "i": ["current_A", "m_i", "current", "i", "I"],
    "p": ["net_active_power_W", "m_p", "active_power", "p", "P"],
    "q": ["net_reactive_power_VAR", "m_q", "reactive_power", "q", "Q"],
    "s": ["net_apparent_power_VA", "m_s", "apparent_power", "s", "S"],
    "fp": ["power_factor", "m_pf", "pf", "fp"],
    "thd_v": ["thd_v_pct", "thd_v", "thd_v_porcentaje", "thdv", "tv"],
    "thd_i": ["thd_i_pct", "thd_i", "thd_i_porcentaje", "thdi", "ti"],
}


def parse_timestamp(ts_val: Any) -> datetime:
    """Parsea un timestamp en formato numérico epoch o cadena ISO 8601 a UTC."""
    if ts_val:
        try:
            if isinstance(ts_val, (int, float)):
                if ts_val > 1e11:
                    ts_val = ts_val / 1000.0
                if ts_val > 1000000000:
                    return datetime.fromtimestamp(ts_val, tz=timezone.utc)
            elif isinstance(ts_val, str):
                return datetime.fromisoformat(ts_val.replace("Z", "+00:00"))
        except (ValueError, TypeError, OverflowError, OSError):
            # Timestamp inválido en el payload: se usa la hora UTC actual como respaldo.
            pass
    return datetime.now(timezone.utc)


def sanear_entero(valor: Any) -> int | None:
    """Convierte un valor a entero; retorna None si no es un número entero válido."""
    if isinstance(valor, bool):
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def sanear_ip(valor: Any) -> str | None:
    """Valida y normaliza una dirección IP; retorna None si es inválida."""
    if not isinstance(valor, str):
        return None
    try:
        return str(ipaddress.ip_address(valor))
    except ValueError:
        return None


def acotar_payload_bruto(payload: dict[str, Any]) -> dict[str, Any]:
    """Reduce el payload bruto persistido a los campos de interés conocidos."""
    wifi = payload.get("wifi_sta")
    device = payload.get("device_info")
    return {
        "wifi_sta": wifi if isinstance(wifi, dict) else {},
        "device_info": device if isinstance(device, dict) else {},
    }


def _extraer_metrica(data: dict[str, Any], metrica: str, suffix: str = "") -> Any:
    sfx_lower = suffix.lower()
    sfx_upper = suffix.upper()
    sfx_clean = suffix.replace("_", "")
    prefixes = [suffix, sfx_lower, sfx_upper, sfx_clean, sfx_clean.upper()]

    aliases = _METRICA_ALIASES.get(metrica, [])
    for pfx in prefixes:
        for alias in aliases:
            key = f"{alias}{pfx}"
            if key in data and data[key] is not None:
                return data[key]
    for alias in aliases:
        if alias in data and data[alias] is not None:
            return data[alias]
    return None


def invertir_fase_ct(fase: MedicionFase) -> MedicionFase:
    """Corrige una fase cuyo TI está clampeado al revés (180° de fase).

    Un TI invertido reporta P y Q con signo opuesto al real; V, I y S no
    dependen del sentido del TI y quedan sin cambios.
    """
    p = fase.potencia_activa
    q = fase.potencia_reactiva
    fp = fase.factor_potencia
    return MedicionFase(
        tension=fase.tension,
        corriente=fase.corriente,
        potencia_activa=PotenciaActiva(vatios=-p.vatios) if p is not None else None,
        potencia_reactiva=PotenciaReactiva(var=-q.var) if q is not None else None,
        potencia_aparente=fase.potencia_aparente,
        factor_potencia=FactorPotencia(valor=-fp.valor) if fp is not None else None,
        thd_v_porcentaje=fase.thd_v_porcentaje,
        thd_i_porcentaje=fase.thd_i_porcentaje,
        thd_v_pct=fase.thd_v_pct,
        thd_i_pct=fase.thd_i_pct,
    )


def rotar_fase_fasorial(fase: MedicionFase, angulo_grados: float) -> MedicionFase:
    """Aplica una rotación fasorial trigonométrica continua de angulo_grados a P y Q."""
    if not angulo_grados:
        return fase
    p_val = fase.potencia_activa.vatios if fase.potencia_activa is not None else None
    q_val = fase.potencia_reactiva.var if fase.potencia_reactiva is not None else None
    if p_val is None and q_val is None:
        return fase

    rad = math.radians(angulo_grados)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    p_in = p_val or 0.0
    q_in = q_val or 0.0

    p_prim = p_in * cos_a + q_in * sin_a
    q_prim = q_in * cos_a - p_in * sin_a

    s_fund = math.hypot(p_prim, q_prim)
    s_prim: float | None = None
    if fase.potencia_aparente is not None:
        s_orig = fase.potencia_aparente.va
        s_orig_fund = math.hypot(p_in, q_in)
        # Componente ortogonal de distorsión armónica D = sqrt(max(0.0, S_orig^2 - S_orig_fund^2)) (IEEE 1459)
        d_cuad = max(0.0, s_orig**2 - s_orig_fund**2)
        s_prim = math.sqrt(s_fund**2 + d_cuad)
    elif p_val is not None or q_val is not None:
        s_prim = s_fund

    fp_val = p_prim / s_prim if (s_prim is not None and s_prim > 0) else None
    if fp_val is not None:
        fp_val = max(-1.0, min(1.0, fp_val))

    return MedicionFase(
        tension=fase.tension,
        corriente=fase.corriente,
        potencia_activa=PotenciaActiva(vatios=p_prim) if p_val is not None else None,
        potencia_reactiva=PotenciaReactiva(var=q_prim) if q_val is not None else None,
        potencia_aparente=PotenciaAparente(va=s_prim) if s_prim is not None else None,
        factor_potencia=FactorPotencia(valor=fp_val) if fp_val is not None else None,
        thd_v_porcentaje=fase.thd_v_porcentaje,
        thd_i_porcentaje=fase.thd_i_porcentaje,
        thd_v_pct=fase.thd_v_pct,
        thd_i_pct=fase.thd_i_pct,
        angulo_correccion=angulo_grados,
    )


def _aplicar_polaridad_y_offsets(
    fr: MedicionFase,
    fs: MedicionFase,
    ft: MedicionFase,
    invertido: bool | None,
    polaridad_ti: dict[str, bool] | None,
    offsets_angulares: dict[str, float] | None,
) -> tuple[MedicionFase, MedicionFase, MedicionFase]:
    # 1. Inversión de polaridad (global o individual por fase)
    if invertido:
        fr, fs, ft = invertir_fase_ct(fr), invertir_fase_ct(fs), invertir_fase_ct(ft)
    elif polaridad_ti:
        if polaridad_ti.get("R") is False:
            fr = invertir_fase_ct(fr)
        if polaridad_ti.get("S") is False:
            fs = invertir_fase_ct(fs)
        if polaridad_ti.get("T") is False:
            ft = invertir_fase_ct(ft)

    # 2. Compensación fasorial por fase
    if offsets_angulares:
        if "R" in offsets_angulares and offsets_angulares["R"] != 0.0:
            fr = rotar_fase_fasorial(fr, offsets_angulares["R"])
        if "S" in offsets_angulares and offsets_angulares["S"] != 0.0:
            fs = rotar_fase_fasorial(fs, offsets_angulares["S"])
        if "T" in offsets_angulares and offsets_angulares["T"] != 0.0:
            ft = rotar_fase_fasorial(ft, offsets_angulares["T"])

    return fr, fs, ft


def aplicar_configuracion_ti(
    fase_r: MedicionFase,
    fase_s: MedicionFase,
    fase_t: MedicionFase,
    invertido: bool | None = False,
    orden_fases: list[str] | str | None = None,
    polaridad_ti: dict[str, bool] | None = None,
    offsets_angulares: dict[str, float] | None = None,
    config: Any = None,
) -> tuple[MedicionFase, MedicionFase, MedicionFase]:
    """Aplica reordenación de fases, inversión global/por fase y rotación fasorial del TI.

    - `orden_fases` es la lista/str que describe a qué fase lógica corresponde
      cada medición en el orden bruto [R, S, T]. Ej: ['S','T','R'] o 'S-R-T'.
    - `invertido` es True para invertir P/Q globalmente en todas las fases.
    - `polaridad_ti` dict por fase ({'R': True, 'S': False, ...}): False invierte esa fase.
    - `offsets_angulares` dict por fase ({'R': -60.0, ...}): compensación angular.
    - `config`: objeto opcional ConfiguracionCalibracionDispositivo.
    """
    if config is not None:
        if orden_fases is None:
            orden_fases = getattr(config, "orden_fases", None)
        if not invertido:
            invertido = getattr(config, "invertido", False)
        if polaridad_ti is None:
            polaridad_ti = getattr(config, "polaridad_ti", None)
        if offsets_angulares is None:
            offsets_angulares = getattr(config, "offsets_angulares", None)

    entradas = [fase_r, fase_s, fase_t]
    etiquetas = ["R", "S", "T"]
    salida: dict[str, MedicionFase] = {"R": fase_r, "S": fase_s, "T": fase_t}

    # Normalizar orden_fases a lista de etiquetas mayúsculas si existe
    if orden_fases:
        orden_norm: list[str] = []
        if isinstance(orden_fases, str):
            try:
                sep = "-" if "-" in orden_fases else ","
                orden_norm = [s.strip().upper() for s in orden_fases.split(sep) if s.strip()]
            except Exception:
                orden_norm = []
        else:
            orden_norm = [str(s).strip().upper() for s in orden_fases if str(s).strip()]

        # Reetiquetar: para cada etiqueta lógica buscar su posición en orden_norm
        for i, etiqueta in enumerate(etiquetas):
            if etiqueta in orden_norm:
                pos = orden_norm.index(etiqueta)
                fase_origen = entradas[pos]
                shift = pos - i
                if shift != 0:
                    angulo = -120.0 * shift
                    fase_origen = rotar_fase_fasorial(fase_origen, angulo)
                salida[etiqueta] = fase_origen

    fr, fs, ft = salida["R"], salida["S"], salida["T"]

    return _aplicar_polaridad_y_offsets(fr, fs, ft, invertido, polaridad_ti, offsets_angulares)


def parse_fase(data: Any, suffix: str = "") -> MedicionFase:
    """Parsea mediciones de una fase individual soportando múltiples convenciones de firmware."""
    if not isinstance(data, dict):
        return MedicionFase()

    v = _extraer_metrica(data, "v", suffix)
    i = _extraer_metrica(data, "i", suffix)
    p = _extraer_metrica(data, "p", suffix)
    q = _extraer_metrica(data, "q", suffix)
    s = _extraer_metrica(data, "s", suffix)
    fp = _extraer_metrica(data, "fp", suffix)
    thd_v = _extraer_metrica(data, "thd_v", suffix)
    thd_i = _extraer_metrica(data, "thd_i", suffix)

    s_calc = CalculadoraPotenciaService.calcular_potencia_aparente(
        float(v) if v is not None else None,
        float(i) if i is not None else None,
    )
    s_final = s_calc if s_calc is not None else (float(s) if s is not None else None)
    fp_calc = CalculadoraPotenciaService.calcular_factor_potencia(float(p) if p is not None else None, s_final)
    fp_final = fp_calc if fp_calc is not None else (float(fp) if fp is not None else None)

    return MedicionFase(
        tension=Tension(voltios=float(v)) if v is not None else None,
        corriente=Corriente(amperios=float(i)) if i is not None else None,
        potencia_activa=PotenciaActiva(vatios=float(p)) if p is not None else None,
        potencia_reactiva=PotenciaReactiva(var=float(q)) if q is not None else None,
        potencia_aparente=PotenciaAparente(va=s_final) if s_final is not None else None,
        factor_potencia=FactorPotencia(valor=fp_final) if fp_final is not None else None,
        thd_v_porcentaje=float(thd_v) if thd_v is not None else None,
        thd_i_porcentaje=float(thd_i) if thd_i is not None else None,
    )
