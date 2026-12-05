"""src/application/use_cases/ingesta/lecturas_automate.py — Lectura de los mensajes del Automate (#289, #540).

Dos formatos: `{id, t, v}` por puerto (documentación; `inst/io`, `rt/io`, `datalogger`) y la lista de
`{id, t, v}` por variable del diagrama de `data/up/v1` (fw V1.4.1).
La forma de `data/up` está confirmada con muestras (tests/fixtures/automate/muestras_fw141.jsonl), solo con las
variables de los acumulados: de los eventos digitales por esa vía no hay muestra.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from src.application.use_cases.ingesta.avisos_automate import AVISOS, campos_seguros
from src.domain.automate.entities import LecturaVariableAutomate
from src.domain.automate.ports import RepositorioLecturasVariableAutomatePort
from src.domain.automate.servicios import a_nivel, interpretar_marca_de_tiempo, interpretar_valor
from src.domain.automate.value_objects import FuenteEstadoAutomate, VariablesAutomate
from src.domain.cargas.value_objects import CANAL_AUTOMATE_MAX, CANAL_AUTOMATE_MIN
from src.domain.telemetria.ports import LoggerPort

UN_MILISEGUNDO = timedelta(milliseconds=1)
# `inst/io` en fw V1.4.1: `{used, free}` con `{t: nombre del puerto, m: modo, v}`. Sin fecha: no se puede ubicar un
# flanco, así que no se ingiere. De `rt/io` no hay muestra.
_CLAVES_FORMATO_USED_FREE = ("used", "free")


class RegistroCanal(NamedTuple):
    canal: int
    nivel: bool
    t_utc: datetime
    seq: int | None
    confiable: bool = True


def desvio_de_reloj_s(registro: RegistroCanal, ahora: datetime, fuente: FuenteEstadoAutomate) -> float:
    """El datalogger y `data/up` llegan con marcas viejas (minutos de atraso en las muestras): no miden el reloj."""
    if fuente in (FuenteEstadoAutomate.DATALOGGER, FuenteEstadoAutomate.DATA_UP):
        return 0.0
    return abs((ahora - registro.t_utc).total_seconds())


def avisar_formato_sin_soporte(logger: LoggerPort | None, dispositivo_id: str, formato: str, payload: Any) -> None:
    AVISOS.avisar(
        logger,
        "automate_formato_sin_soporte",
        (dispositivo_id, formato),
        dispositivo_id=dispositivo_id,
        formato=formato,
        campos=campos_seguros(payload),
    )


def _descartar(logger: LoggerPort | None, dispositivo_id: str, motivo: str, ident: int | None = None) -> None:
    AVISOS.avisar(
        logger,
        "automate_lectura_invalida",
        (dispositivo_id, motivo, str(ident)),
        dispositivo_id=dispositivo_id,
        motivo=motivo,
        id=ident,
    )


def _id_entero(item: Any) -> int | None:
    ident = item.get("id") if isinstance(item, dict) else None
    return ident if isinstance(ident, int) and not isinstance(ident, bool) else None


def registros_de_puertos(
    payload: Any, zona: str, formato: str, dispositivo_id: str, logger: LoggerPort | None
) -> list[RegistroCanal]:
    """Lecturas digitales por puerto, ordenadas por `t`. Lo que no entra se avisa y se descarta."""
    if isinstance(payload, dict) and any(clave in payload for clave in _CLAVES_FORMATO_USED_FREE):
        avisar_formato_sin_soporte(logger, dispositivo_id, formato, payload)
        return []
    items = payload if isinstance(payload, list) else [payload]
    seq_mensaje = payload.get("seq") if isinstance(payload, dict) else None
    registros: list[RegistroCanal] = []
    for item in items:
        canal = _id_entero(item)
        if canal is None:
            avisar_formato_sin_soporte(logger, dispositivo_id, formato, item)
            continue
        if not CANAL_AUTOMATE_MIN <= canal <= CANAL_AUTOMATE_MAX:
            _descartar(logger, dispositivo_id, "puerto_no_digital", canal)  # analógicos (13 y 14) y otros
            continue
        nivel = a_nivel(item.get("v"))
        marca = interpretar_marca_de_tiempo(item.get("t"), zona)
        if nivel is None or marca is None:
            _descartar(logger, dispositivo_id, "nivel_o_tiempo", canal)
            continue
        seq = item.get("seq", seq_mensaje)
        seq_valido = seq if isinstance(seq, int) and not isinstance(seq, bool) else None
        registros.append(RegistroCanal(canal, nivel, marca.instante, seq_valido, marca.confiable))
    return sorted(registros, key=lambda r: r.t_utc)


def es_otro_flanco_del_mismo_segundo(t_utc: datetime, previo: datetime) -> bool:
    """Solo una marca sin fracción (resolución de 1 s) puede repetirse en dos hechos distintos."""
    return t_utc == previo and t_utc.microsecond == 0


def separar_mismo_instante(registros: Iterable[RegistroCanal]) -> list[RegistroCanal]:
    """Con resolución de 1 s, dos flancos de un canal traen la misma `t`: cada cambio se corre 1 ms.

    SUPUESTO (#540): el orden dentro del mensaje es el orden en que ocurrieron. El corrimiento depende solo
    del mensaje, así un reenvío produce las mismas marcas.
    """
    ultimos: dict[int, tuple[datetime, RegistroCanal]] = {}
    resultado: list[RegistroCanal] = []
    for registro in registros:
        previo = ultimos.get(registro.canal)
        ajustado = registro
        if previo is not None and es_otro_flanco_del_mismo_segundo(registro.t_utc, previo[0]):
            if previo[1].nivel == registro.nivel:
                continue
            ajustado = registro._replace(t_utc=previo[1].t_utc + UN_MILISEGUNDO)
        ultimos[registro.canal] = (registro.t_utc, ajustado)
        resultado.append(ajustado)
    return sorted(resultado, key=lambda r: r.t_utc)


class IngestorVariablesAutomate:
    """`data/up/v1`: guarda cada valor crudo y devuelve los eventos digitales de variables asignadas a un canal."""

    def __init__(
        self,
        repo: RepositorioLecturasVariableAutomatePort | None,
        variables: VariablesAutomate,
        zona: str,
        logger: LoggerPort | None,
    ) -> None:
        self.repo = repo
        self.variables = variables
        self.zona = zona
        self.logger = logger

    def ejecutar(self, dispositivo_id: str, payload: Any, ahora: datetime) -> list[RegistroCanal]:
        if not isinstance(payload, list):
            avisar_formato_sin_soporte(self.logger, dispositivo_id, "data/up", payload)
            return []
        digitales: list[RegistroCanal] = []
        for item in payload:
            lectura = self._interpretar(dispositivo_id, item, ahora)
            if lectura is None:
                continue
            if self.repo is None:
                _descartar(self.logger, dispositivo_id, "sin_repositorio", lectura.variable_id)
            else:
                self.repo.guardar(lectura)
            canal = self.variables.canal_de(lectura.variable_id)
            if canal is not None:
                nivel = a_nivel(lectura.valor)
                if nivel is None:
                    _descartar(self.logger, dispositivo_id, "evento_no_binario", lectura.variable_id)
                else:
                    digitales.append(RegistroCanal(canal, nivel, lectura.t_utc, None, lectura.hora_confiable))
            elif not self.variables.es_acumulado(lectura.variable_id):
                self._avisar_desconocida(dispositivo_id, lectura.variable_id)
        return sorted(digitales, key=lambda r: r.t_utc)

    def _interpretar(self, dispositivo_id: str, item: Any, ahora: datetime) -> LecturaVariableAutomate | None:
        variable = _id_entero(item)
        if variable is None or not 0 <= variable <= 2_147_483_647:
            avisar_formato_sin_soporte(self.logger, dispositivo_id, "data/up", item)
            return None
        valor = interpretar_valor(item.get("v"))
        marca = interpretar_marca_de_tiempo(item.get("t"), self.zona)
        if valor is None or marca is None:
            _descartar(self.logger, dispositivo_id, "valor_o_tiempo", variable)
            return None
        if valor < 0 and self.variables.es_acumulado(variable):
            _descartar(self.logger, dispositivo_id, "acumulado_negativo", variable)
            return None
        return LecturaVariableAutomate(dispositivo_id, variable, marca.instante, valor, ahora, marca.confiable)

    def _avisar_desconocida(self, dispositivo_id: str, variable: int) -> None:
        AVISOS.avisar(
            self.logger,
            "automate_variable_desconocida",
            (dispositivo_id, str(variable)),
            dispositivo_id=dispositivo_id,
            id=variable,
        )
