"""src/domain/telemetria/servicios/episodios_ti.py — Cuándo avisar por una alarma de TI que va y viene (#327)."""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from src.domain.telemetria.entities import AlertaDispositivo

TIPOS_DE_TI = ("TI_INVERTIDO", "TI_DESCONECTADO", "TIS_EN_MISMA_FASE", "CRUCE_TI_FASE", "POTENCIA_NEGATIVA")
UNION = timedelta(minutes=30)
DURACION_PARA_AVISAR = timedelta(minutes=30)
ENTRE_CORREOS = timedelta(hours=24)


@dataclass(frozen=True)
class EpisodioTI:
    """La misma alarma del mismo equipo, aunque se haya cerrado y vuelto a abrir a menos de 30 minutos."""

    tipo: str
    desde: datetime
    hasta: datetime | None
    aperturas: int = 1

    def vigente(self, ahora: datetime) -> bool:
        return self.hasta is None or ahora - self.hasta < UNION

    def llego_a_durar(self, ahora: datetime) -> bool:
        return (self.hasta or ahora) - self.desde >= DURACION_PARA_AVISAR

    def con(self, alerta: AlertaDispositivo) -> "EpisodioTI":
        # Dos fases a la vez son dos alarmas del mismo tipo: el episodio sigue abierto mientras quede una.
        cierres = (self.hasta, alerta.resuelta_en)
        hasta = None if None in cierres else max(c for c in cierres if c is not None)
        return replace(self, hasta=hasta, aperturas=self.aperturas + 1)


@dataclass(frozen=True)
class CorreoTIEnviado:
    enviado_en: datetime
    tipos: frozenset[str]


def episodios_vigentes(alertas: Iterable[AlertaDispositivo], ahora: datetime) -> list[EpisodioTI]:
    """De un solo equipo. Uno por tipo, el más viejo primero."""
    ultimos: dict[str, EpisodioTI] = {}
    for alerta in sorted(alertas, key=lambda a: a.disparada_en):
        previo = ultimos.get(alerta.tipo_alerta)
        if previo is not None and previo.vigente(alerta.disparada_en):
            ultimos[alerta.tipo_alerta] = previo.con(alerta)
        else:
            ultimos[alerta.tipo_alerta] = EpisodioTI(alerta.tipo_alerta, alerta.disparada_en, alerta.resuelta_en)
    return sorted((e for e in ultimos.values() if e.vigente(ahora)), key=lambda e: e.desde)


def hay_que_avisar(episodios: Sequence[EpisodioTI], enviados: Collection[CorreoTIEnviado], ahora: datetime) -> bool:
    """Un correo por episodio y uno por equipo cada 24 horas, salvo que aparezca un tipo nuevo."""
    recientes = [c for c in enviados if ahora - c.enviado_en < ENTRE_CORREOS]
    ya_avisados = {tipo for c in recientes for tipo in c.tipos}
    return any(
        not any(e.tipo in c.tipos and c.enviado_en >= e.desde for c in enviados)
        and (not recientes or e.tipo not in ya_avisados)
        for e in episodios
        if e.llego_a_durar(ahora)
    )
