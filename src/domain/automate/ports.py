"""src/domain/automate/ports.py — Puerto de persistencia de estados de entradas del autómata (issue #289)."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime

from src.domain.automate.entities import (
    EstadoEntradaAutomate,
    LecturaProduccionAutomate,
    LecturaVariableAutomate,
    TransicionConectividadAutomate,
)


class RepositorioEstadosEntradaAutomatePort(ABC):
    @abstractmethod
    def guardar(self, estado: EstadoEntradaAutomate) -> bool:
        """Guarda el estado. Devuelve False si ya había una fila para ese (dispositivo, canal, t_utc)."""

    @abstractmethod
    def ultimo_estado(self, dispositivo_id: str, canal: int) -> EstadoEntradaAutomate | None:
        """Estado más reciente por `t_utc` del canal, o None si no hay ninguno."""

    @abstractmethod
    def estado_previo(self, dispositivo_id: str, canal: int, antes_de: datetime) -> EstadoEntradaAutomate | None:
        """Estado más reciente anterior a `antes_de` para ese (dispositivo, canal), o None si no existe."""

    @abstractmethod
    def listar_por_ventana(
        self, dispositivo_id: str, canal: int, desde: datetime, hasta: datetime
    ) -> Sequence[EstadoEntradaAutomate]:
        """Lista los estados ordenados cronológicamente en el intervalo cerrado `[desde, hasta]`."""


class RepositorioProduccionAutomatePort(ABC):
    @abstractmethod
    def guardar(self, lectura: LecturaProduccionAutomate) -> bool:
        """Guarda el conteo. Devuelve False si ya había una fila para ese (dispositivo, canal, t_utc)."""

    @abstractmethod
    def ultimo_acumulado(self, dispositivo_id: str, canal: int) -> int | None:
        """Acumulado más reciente del canal (por `t_utc`), o None si no hay conteos."""

    def listar_por_ventana(
        self, dispositivo_id: str, desde: datetime, hasta: datetime
    ) -> Sequence[LecturaProduccionAutomate]:
        """Lista los conteos ordenados cronológicamente en el intervalo cerrado `[desde, hasta]`."""
        return ()


class RepositorioLecturasVariableAutomatePort(ABC):
    @abstractmethod
    def guardar(self, lectura: LecturaVariableAutomate) -> bool:
        """Guarda la lectura. Devuelve False si ya había una igual (dispositivo, variable, t_utc, valor)."""

    @abstractmethod
    def listar_para_produccion(
        self, dispositivo_id: str, variable_id: int, desde: datetime, hasta: datetime
    ) -> Sequence[LecturaVariableAutomate]:
        """Lecturas de `[desde, hasta)` más las de los dos instantes anteriores a `desde`, que dan la base."""

    @abstractmethod
    def listar_ultimas(self, dispositivo_id: str, variable_id: int) -> Sequence[LecturaVariableAutomate]:
        """Lecturas de los dos instantes más recientes de la variable; vacío si no hay ninguna."""


class RepositorioTransicionesConectividadPort(ABC):
    @abstractmethod
    def guardar(self, transicion: TransicionConectividadAutomate) -> bool:
        """Guarda la transición. Devuelve False si ya había un registro en ese instante."""

    @abstractmethod
    def ultima_transicion(self, dispositivo_id: str) -> TransicionConectividadAutomate | None:
        """Última transición registrada para el dispositivo, o None."""

    @abstractmethod
    def transicion_previa(self, dispositivo_id: str, antes_de: datetime) -> TransicionConectividadAutomate | None:
        """Transición más reciente anterior a `antes_de`, o None."""

    @abstractmethod
    def listar_por_ventana(
        self, dispositivo_id: str, desde: datetime, hasta: datetime
    ) -> Sequence[TransicionConectividadAutomate]:
        """Lista las transiciones en el rango `[desde, hasta]`, ordenadas cronológicamente."""
