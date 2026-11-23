"""src/domain/automate/derivacion_intervalos.py — Intervalos de marcha a partir de los cambios de un contactor (issue #292).

Lógica pura: sin base de datos, sin reloj del sistema. La entrada son los estados de un canal (cambios de nivel
con su `t_utc`); la salida, los intervalos `[inicio, fin)` en los que la máquina estuvo en marcha.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

REBOTE_MIN_S_POR_DEFECTO = 1.0


@dataclass(frozen=True)
class PoliticaDerivacion:
    """Parámetros de la derivación. `rebote_min_s` es el filtro de rebote del contacto (propuesta: 1,0 s).

    Un pulso activo más corto se descarta. Un hueco inactivo más corto que este valor entre dos pulsos activos
    se considera rebote y los une en un solo intervalo.
    """

    rebote_min_s: float = REBOTE_MIN_S_POR_DEFECTO

    def __post_init__(self) -> None:
        if self.rebote_min_s < 0:
            raise ValueError("rebote_min_s no puede ser negativo.")


@dataclass(frozen=True)
class IntervaloMarcha:
    """Un intervalo `[inicio_utc, fin_utc)` en marcha, con sus marcas de calidad."""

    inicio_utc: datetime
    fin_utc: datetime
    abierto_al_cierre: bool = False  # la máquina seguía en marcha al cerrar la ventana: se truncó en `hasta`
    con_hueco: bool = False  # el inicio no está observado (bajada sin subida previa): se usó el inicio de la ventana

    def __post_init__(self) -> None:
        if self.inicio_utc.tzinfo is None or self.fin_utc.tzinfo is None:
            raise ValueError("Los instantes del intervalo deben tener zona UTC.")
        if self.fin_utc <= self.inicio_utc:
            raise ValueError("fin_utc debe ser posterior a inicio_utc.")

    @property
    def duracion(self) -> timedelta:
        return self.fin_utc - self.inicio_utc


@dataclass(frozen=True)
class ResultadoDerivacion:
    intervalos: tuple[IntervaloMarcha, ...] = ()
    huecos: int = 0  # bajadas sin subida previa observada, cada una cuenta una vez
    duplicados_descartados: int = 0
    rebotes_descartados: int = 0


@dataclass
class _PulsoMut:
    inicio: datetime
    fin: datetime
    abierto_al_cierre: bool = False
    con_hueco: bool = False


def _extraer_t_y_valor(obj: Any) -> tuple[datetime, bool]:
    t = getattr(obj, "t_utc", None)
    if t is None:
        t = getattr(obj, "instante", None) or getattr(obj, "timestamp", None)
    v = getattr(obj, "valor", None)
    if v is None:
        v = getattr(obj, "nivel", None)
    if t is None or v is None:
        raise ValueError(f"Objeto no tiene atributos de tiempo y nivel: {obj}")
    if t.tzinfo is None:
        raise ValueError(f"Instante {t} debe tener zona horaria UTC.")
    return t, bool(v)


def _filtrar_duplicados(
    estados_en_ventana: list[Any],
    estado_previo: Any | None,
) -> tuple[list[tuple[datetime, bool]], int, bool]:
    duplicados_descartados = 0
    transiciones_filtradas: list[tuple[datetime, bool]] = []
    ultimo_valor: bool | None = None
    if estado_previo is not None:
        _, ultimo_valor = _extraer_t_y_valor(estado_previo)

    primer_evento_visto = False
    primer_evento_fue_bajada = False

    for e in estados_en_ventana:
        t, val = _extraer_t_y_valor(e)
        if not primer_evento_visto:
            primer_evento_visto = True
            if val is False:
                primer_evento_fue_bajada = True

        if ultimo_valor is not None and val == ultimo_valor:
            duplicados_descartados += 1
            continue
        transiciones_filtradas.append((t, val))
        ultimo_valor = val

    return transiciones_filtradas, duplicados_descartados, primer_evento_fue_bajada


def _construir_pulsos_iniciales(
    transiciones: list[tuple[datetime, bool]],
    desde: datetime,
    hasta: datetime,
    estado_previo: Any | None,
    primer_evento_fue_bajada: bool,
) -> tuple[list[_PulsoMut], int]:
    pulsos: list[_PulsoMut] = []
    en_marcha = False
    inicio_actual: datetime = desde
    con_hueco_actual = False
    huecos = 0

    if estado_previo is not None:
        if bool(_extraer_t_y_valor(estado_previo)[1]):
            en_marcha = True
            inicio_actual = desde
            con_hueco_actual = False
        else:
            en_marcha = False
    elif primer_evento_fue_bajada:
        en_marcha = True
        inicio_actual = desde
        con_hueco_actual = True
        huecos += 1

    for t, val in transiciones:
        if val is True:
            en_marcha = True
            inicio_actual = t
            con_hueco_actual = False
        else:
            if en_marcha:
                if t > inicio_actual:
                    pulsos.append(
                        _PulsoMut(
                            inicio=inicio_actual,
                            fin=t,
                            con_hueco=con_hueco_actual,
                            abierto_al_cierre=False,
                        )
                    )
                en_marcha = False
                con_hueco_actual = False

    if en_marcha and hasta > inicio_actual:
        pulsos.append(
            _PulsoMut(
                inicio=inicio_actual,
                fin=hasta,
                con_hueco=con_hueco_actual,
                abierto_al_cierre=True,
            )
        )

    return pulsos, huecos


def _aplicar_filtros_rebote(pulsos: list[_PulsoMut], rebote_td: timedelta) -> tuple[list[_PulsoMut], int]:
    rebotes_descartados = 0
    if rebote_td > timedelta(0) and len(pulsos) > 1:
        pulsos_fusionados: list[_PulsoMut] = [pulsos[0]]
        for p_sig in pulsos[1:]:
            p_ant = pulsos_fusionados[-1]
            hueco_inactivo = p_sig.inicio - p_ant.fin
            if timedelta(0) <= hueco_inactivo < rebote_td:
                p_ant.fin = p_sig.fin
                p_ant.abierto_al_cierre = p_sig.abierto_al_cierre
                p_ant.con_hueco = p_ant.con_hueco or p_sig.con_hueco
                rebotes_descartados += 1
            else:
                pulsos_fusionados.append(p_sig)
        pulsos = pulsos_fusionados

    pulsos_validos: list[_PulsoMut] = []
    for p in pulsos:
        duracion = p.fin - p.inicio
        if not p.abierto_al_cierre and rebote_td > timedelta(0) and duracion < rebote_td:
            rebotes_descartados += 1
            continue
        pulsos_validos.append(p)

    return pulsos_validos, rebotes_descartados


def _aplicar_truncamiento_offline(
    pulsos: list[_PulsoMut], periodos_offline: Sequence[tuple[datetime, datetime]]
) -> list[_PulsoMut]:
    if not periodos_offline:
        return pulsos
    pulsos_offline: list[_PulsoMut] = []
    for p in pulsos:
        p_actual = p
        for off_inicio, _off_fin in periodos_offline:
            if p_actual.inicio < off_inicio < p_actual.fin:
                p_actual.fin = off_inicio
                p_actual.con_hueco = True
        if p_actual.fin > p_actual.inicio:
            pulsos_offline.append(p_actual)
    return pulsos_offline


def derivar_intervalos(
    estados: Sequence[Any],
    desde: datetime,
    hasta: datetime,
    politica: PoliticaDerivacion | None = None,
    estado_previo: Any | None = None,
    periodos_offline: Sequence[tuple[datetime, datetime]] = (),
) -> ResultadoDerivacion:
    """Deriva los intervalos de marcha en `[desde, hasta)` a partir de los cambios de nivel."""
    if desde.tzinfo is None or hasta.tzinfo is None:
        raise ValueError("desde y hasta deben tener zona UTC.")
    if hasta <= desde:
        raise ValueError("hasta debe ser posterior a desde.")

    if politica is None:
        politica = PoliticaDerivacion()
    rebote_td = timedelta(seconds=politica.rebote_min_s)

    previos = [e for e in estados if _extraer_t_y_valor(e)[0] < desde]
    en_ventana = [e for e in estados if desde <= _extraer_t_y_valor(e)[0] <= hasta]
    en_ventana.sort(key=lambda e: _extraer_t_y_valor(e)[0])

    if estado_previo is None and previos:
        previos.sort(key=lambda e: _extraer_t_y_valor(e)[0])
        estado_previo = previos[-1]

    transiciones, duplicados, primer_bajada = _filtrar_duplicados(en_ventana, estado_previo)
    pulsos, huecos = _construir_pulsos_iniciales(transiciones, desde, hasta, estado_previo, primer_bajada)
    pulsos, rebotes = _aplicar_filtros_rebote(pulsos, rebote_td)
    pulsos = _aplicar_truncamiento_offline(pulsos, periodos_offline)

    intervalos_finales = tuple(
        IntervaloMarcha(
            inicio_utc=p.inicio,
            fin_utc=p.fin,
            abierto_al_cierre=p.abierto_al_cierre,
            con_hueco=p.con_hueco,
        )
        for p in pulsos
    )

    return ResultadoDerivacion(
        intervalos=intervalos_finales,
        huecos=huecos,
        duplicados_descartados=duplicados,
        rebotes_descartados=rebotes,
    )


def reconstruir_periodos_offline(
    transiciones: Sequence[Any],
    desde: datetime,
    hasta: datetime,
    transicion_previa: Any | None = None,
) -> tuple[list[tuple[datetime, datetime]], float]:
    """Reconstruye los intervalos [inicio_off, fin_off] acotados a [desde, hasta) y calcula la cobertura (0.0 a 100.0).

    Cada objeto en `transiciones` y `transicion_previa` debe exponer `estado` y `t_utc`.
    """
    if desde.tzinfo is None or hasta.tzinfo is None:
        raise ValueError("desde y hasta deben tener zona UTC.")
    if hasta <= desde:
        raise ValueError("hasta debe ser posterior a desde.")

    duracion_total_s = (hasta - desde).total_seconds()
    if duracion_total_s <= 0:
        return [], 0.0

    # Estado al inicio de la ventana
    en_linea = True
    if transicion_previa is not None:
        est = getattr(transicion_previa, "estado", None)
        val = getattr(est, "value", est)
        en_linea = str(val).upper() == "ONLINE"

    trans_ordenadas = sorted(transiciones, key=lambda t: t.t_utc)
    periodos_offline: list[tuple[datetime, datetime]] = []
    inicio_off: datetime | None = desde if not en_linea else None

    for tr in trans_ordenadas:
        t = tr.t_utc
        est_val = tr.estado
        val = getattr(est_val, "value", est_val)
        es_online = str(val).upper() == "ONLINE"

        # Acotar al rango de la ventana
        t_acotado = max(desde, min(hasta, t))

        if not es_online and en_linea:
            # Flanco a OFFLINE
            en_linea = False
            inicio_off = t_acotado
        elif es_online and not en_linea:
            # Flanco a ONLINE
            en_linea = True
            if inicio_off is not None and t_acotado > inicio_off:
                periodos_offline.append((inicio_off, t_acotado))
            inicio_off = None

    if not en_linea and inicio_off is not None and hasta > inicio_off:
        periodos_offline.append((inicio_off, hasta))

    segundos_offline = sum((fin - ini).total_seconds() for ini, fin in periodos_offline)
    segundos_online = max(0.0, duracion_total_s - segundos_offline)
    cobertura_pct = round((segundos_online / duracion_total_s) * 100.0, 2)

    return periodos_offline, cobertura_pct
