"""src/domain/asistencia/services.py — Reglas del diagnóstico de asistencia técnica (#321).

Reglas propias y deterministas, sin IA ni terceros. Cada hallazgo sale de un dato guardado; si falta, se dice.
"""

from collections.abc import Iterable, Sequence
from datetime import datetime, timezone

from src.domain.asistencia.entities import Diagnostico, EvidenciaEquipo, Hallazgo
from src.domain.asistencia.textos_alarma import describir_alarma
from src.domain.asistencia.value_objects import MotivoAsistencia, NivelHallazgo
from src.domain.telemetria.entities import AlertaDispositivo, Dispositivo, LecturaInstantanea
from src.domain.telemetria.textos_alerta import NO_ABRAS_EL_TABLERO
from src.domain.telemetria.value_objects import EstadoDispositivo, SeveridadAlerta

# Seguridad eléctrica: ninguna sugerencia puede llevar a un cliente a abrir un tablero.
SUGERENCIAS: dict[MotivoAsistencia, str] = {
    MotivoAsistencia.SIN_DATOS: (
        "Fijate si hubo un corte de luz o si se cayó internet en la planta. Si sigue igual, abrí un caso. "
        "No abras el tablero: eso lo hace solo personal electricista habilitado."
    ),
    MotivoAsistencia.MEDICION_DUDOSA: (
        "Si tenés otra medición de la misma hora, contanos los valores en un caso. "
        "No abras el tablero para medir: eso lo hace solo personal electricista habilitado."
    ),
    MotivoAsistencia.ALARMA: (
        f"Si no sabés qué hacer con una alarma, abrí un caso y contanos cuál es. {NO_ABRAS_EL_TABLERO}"
    ),
    MotivoAsistencia.USO_DE_LA_APP: "Abrí un caso y contanos qué querés hacer y en qué pantalla estás.",
    MotivoAsistencia.OTRO: "Abrí un caso y contanos qué necesitás.",
}
_AVISO_INACTIVO = " El equipo figura como inactivo."
_ORDEN_SEVERIDAD = {SeveridadAlerta.CRITICAL: 0, SeveridadAlerta.WARNING: 1, SeveridadAlerta.INFO: 2}


def _utc(momento: datetime) -> datetime:
    return momento.replace(tzinfo=timezone.utc) if momento.tzinfo is None else momento.astimezone(timezone.utc)


def _numero(valor: float, decimales: int) -> str:
    return f"{valor:.{decimales}f}".replace(".", ",")


def _hallazgo(equipo: Dispositivo, codigo: str, nivel: NivelHallazgo, texto: str, en: datetime | None) -> Hallazgo:
    return Hallazgo(codigo, nivel, texto, equipo.id, equipo.nombre, _utc(en) if en else None)


class DiagnosticadorAsistencia:
    """Convierte la evidencia de los equipos en hallazgos, según el motivo que eligió el cliente."""

    def __init__(self, segundos_sin_datos: float) -> None:
        self._segundos_sin_datos = segundos_sin_datos

    def evaluar(self, motivo: MotivoAsistencia, equipos: Sequence[EvidenciaEquipo], ahora: datetime) -> Diagnostico:
        return Diagnostico(tuple(self._hallazgos(motivo, equipos, _utc(ahora))), SUGERENCIAS[motivo], _utc(ahora))

    def _hallazgos(
        self, motivo: MotivoAsistencia, equipos: Sequence[EvidenciaEquipo], ahora: datetime
    ) -> Iterable[Hallazgo]:
        if not motivo.revisa_equipos:
            return []
        if not equipos:
            texto = "La planta no tiene equipos cargados."
            return [Hallazgo("planta_sin_equipos", NivelHallazgo.SIN_DATO, texto)]
        if motivo is MotivoAsistencia.ALARMA:
            return self._alarmas(equipos, ahora)
        hallazgos: list[Hallazgo] = []
        for evidencia in equipos:
            hallazgos.append(self.estado(evidencia, ahora))
            if motivo is MotivoAsistencia.MEDICION_DUDOSA:
                hallazgos.append(self.lectura(evidencia, ahora))
        return hallazgos

    def _es_vieja(self, momento: datetime, ahora: datetime) -> bool:
        return (ahora - _utc(momento)).total_seconds() > self._segundos_sin_datos

    def estado(self, evidencia: EvidenciaEquipo, ahora: datetime) -> Hallazgo:
        """Estado guardado, contrastado con la hora del último dato: si no coinciden, nunca es `ok`."""
        equipo = evidencia.dispositivo
        lectura_en = evidencia.ultima_lectura.registrado_en if evidencia.ultima_lectura else None
        momentos = [_utc(m) for m in (equipo.visto_por_ultima_vez, lectura_en) if m is not None]
        ultimo = max(momentos, default=None)
        if not equipo.esta_activo:
            texto = "El equipo figura como inactivo: no se espera que envíe datos."
            return _hallazgo(equipo, "equipo_inactivo", NivelHallazgo.ATENCION, texto, ultimo)
        if ultimo is None:
            texto = "No hay ningún dato registrado de este equipo."
            return _hallazgo(equipo, "equipo_sin_registros", NivelHallazgo.SIN_DATO, texto, None)
        if equipo.estado == EstadoDispositivo.OFFLINE:
            return _hallazgo(equipo, "equipo_sin_senal", NivelHallazgo.PROBLEMA, "El equipo no envía datos.", ultimo)
        if self._es_vieja(ultimo, ahora):
            texto = "El equipo figura conectado, pero su último dato no es reciente."
            return _hallazgo(equipo, "equipo_dato_atrasado", NivelHallazgo.ATENCION, texto, ultimo)
        if lectura_en is not None and self._es_vieja(lectura_en, ahora):
            texto = "El equipo está conectado, pero su última medición no es reciente."
            return _hallazgo(equipo, "equipo_medicion_atrasada", NivelHallazgo.ATENCION, texto, lectura_en)
        return _hallazgo(equipo, "equipo_con_datos", NivelHallazgo.OK, "El equipo envía datos.", ultimo)

    def lectura(self, evidencia: EvidenciaEquipo, ahora: datetime) -> Hallazgo:
        """Valores de la última lectura. Nunca es `ok`: el sistema no puede comprobar que sean correctos."""
        equipo, lectura = evidencia.dispositivo, evidencia.ultima_lectura
        inactivo = "" if equipo.esta_activo else _AVISO_INACTIVO
        valores = _describir_valores(equipo, lectura) if lectura else ""
        if lectura is None or not valores:
            texto = "No hay mediciones registradas de este equipo." + inactivo
            en = lectura.registrado_en if lectura else None
            return _hallazgo(equipo, "lectura_sin_valores", NivelHallazgo.SIN_DATO, texto, en)
        if self._es_vieja(lectura.registrado_en, ahora):
            texto = f"Última lectura, que no es reciente: {valores}.{inactivo}"
            return _hallazgo(equipo, "lectura_atrasada", NivelHallazgo.ATENCION, texto, lectura.registrado_en)
        nivel = NivelHallazgo.INFORMATIVO if equipo.esta_activo else NivelHallazgo.ATENCION
        return _hallazgo(
            equipo, "lectura_reciente", nivel, f"Última lectura: {valores}.{inactivo}", lectura.registrado_en
        )

    def _alarmas(self, equipos: Sequence[EvidenciaEquipo], ahora: datetime) -> list[Hallazgo]:
        """Alarmas abiertas y, además, los equipos sin datos al día: sin datos no se detectan alarmas nuevas."""
        abiertas = [(e.dispositivo, a) for e in equipos for a in e.alertas_abiertas if not a.esta_resuelta]
        abiertas.sort(key=lambda par: _detectada_en(par[1]), reverse=True)
        abiertas.sort(key=lambda par: _ORDEN_SEVERIDAD[par[1].severidad])
        hallazgos = [_alarma(equipo, alerta) for equipo, alerta in abiertas]
        if not hallazgos:
            hallazgos.append(Hallazgo("sin_alarmas_abiertas", NivelHallazgo.OK, "No hay alarmas abiertas."))
        estados = (self.estado(e, ahora) for e in equipos)
        return hallazgos + [h for h in estados if h.nivel is not NivelHallazgo.OK]


def _detectada_en(alerta: AlertaDispositivo) -> datetime:
    return _utc(alerta.ultima_deteccion_en or alerta.disparada_en)


def _alarma(equipo: Dispositivo, alerta: AlertaDispositivo) -> Hallazgo:
    nivel = NivelHallazgo.PROBLEMA if alerta.severidad is SeveridadAlerta.CRITICAL else NivelHallazgo.ATENCION
    texto = describir_alarma(alerta) + ("" if equipo.esta_activo else _AVISO_INACTIVO)
    return _hallazgo(equipo, "alarma_abierta", nivel, texto, _detectada_en(alerta))


def _describir_valores(equipo: Dispositivo, lectura: LecturaInstantanea) -> str:
    fases = (("R", lectura.fase_r), ("S", lectura.fase_s), ("T", lectura.fase_t))
    con_ti = {f.strip().upper() for f in (equipo.fases_con_ti or "").split(",")}
    tensiones = [f"{n} {_numero(f.tension.voltios, 1)} V" for n, f in fases if f.tension]
    corrientes = [f"{n} {_numero(f.corriente.amperios, 1)} A" for n, f in fases if f.corriente and n in con_ti]
    partes = []
    if tensiones:
        partes.append(f"tensión {', '.join(tensiones)}")
    if corrientes:
        partes.append(f"corriente {', '.join(corrientes)}")
    if lectura.potencia_activa_total:
        partes.append(f"potencia activa {_numero(lectura.potencia_activa_total.vatios / 1000, 2)} kW")
    if lectura.factor_potencia_total:
        partes.append(f"factor de potencia {_numero(lectura.factor_potencia_total.valor, 2)}")
    return "; ".join(partes)
