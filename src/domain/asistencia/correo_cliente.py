"""src/domain/asistencia/correo_cliente.py — Correo a quien abrió el caso cuando no leyó la respuesta (#325)."""

from abc import ABC, abstractmethod
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta

from src.domain.telemetria.value_objects import ResultadoEnvioCorreo

ESPERA = timedelta(minutes=2)
# Al encenderlo, o después de una caída larga, no salen avisos de respuestas viejas.
ANTIGUEDAD_MAXIMA = timedelta(hours=24)
APP_DE_PRODUCCION = "https://app.datamaq.com.ar"


@dataclass(frozen=True)
class RespuestaSinLeer:
    """Una tanda: todo lo que contestó DataMaq desde la última lectura."""

    conversacion_id: str
    caso_id: str
    usuario_id: str
    planta_id: str
    hasta_mensaje_id: int


@dataclass(frozen=True)
class PoliticaCorreoCliente:
    """`internos` escribe solo a la lista. `clientes` escribe a cualquiera, y solo desde la app de producción.

    Staging tiene usuarios reales copiados de producción: un modo mal cargado no puede alcanzarlos.
    """

    modo: str
    internos: Collection[str]
    app_url: str

    @property
    def encendida(self) -> bool:
        return self.modo in ("internos", "clientes")

    def permite(self, direccion: str) -> bool:
        if self.modo == "clientes" and self.app_url == APP_DE_PRODUCCION:
            return True
        return self.encendida and direccion.lower() in {i.lower() for i in self.internos}


class RepositorioCorreoClientePort(ABC):
    @abstractmethod
    def por_avisar(self, desde: datetime, hasta: datetime, limite: int) -> list[RespuestaSinLeer]:
        """Tandas con la primera respuesta anterior a `hasta` y la última posterior a `desde`, todavía sin avisar."""

    @abstractmethod
    def marcar_avisada(self, respuesta: RespuestaSinLeer) -> None:
        """No se vuelve a avisar en esa conversación hasta que la lea. Confirma."""


class CorreoClientePort(ABC):
    @abstractmethod
    def avisar(self, direccion: str, planta: str, caso_id: str) -> ResultadoEnvioCorreo:
        """Sin el contenido de la respuesta."""
