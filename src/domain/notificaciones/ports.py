"""src/domain/notificaciones/ports.py."""

from abc import ABC, abstractmethod

from src.domain.notificaciones.entities import ActuadorIoT


class PublicadorAlarmaPort(ABC):
    """Puerto para publicar comandos de alarma y actuación."""

    @abstractmethod
    async def publicar_alarma_sonora(self, activar: bool, device_id: str | None = None) -> bool:
        """Publica comando de activación/desactivación de alarma.

        Args:
            activar: True para activar alarma, False para desactivar.
            device_id: ID Tuya del dispositivo destinatario opcional.

        Returns:
            True si la publicación fue exitosa, False en caso contrario.
        """

    @abstractmethod
    async def publicar_comando_actuador(
        self,
        actuador: ActuadorIoT,
        accion: str,
        duracion_segundos: int | None = None,
    ) -> bool:
        """Publica un comando específico hacia el actuador IoT.

        Args:
            actuador: Instancia del actuador a controlar.
            accion: Acción a ejecutar (e.g. ACTIVAR, DESACTIVAR, PULSO).
            duracion_segundos: Duración opcional de la actuación en segundos.

        Returns:
            True si la publicación fue exitosa, False en caso contrario.
        """


class RepositorioActuadoresPort(ABC):
    """Puerto de persistencia para actuadores IoT."""

    @abstractmethod
    def obtener_por_id(self, actuador_id: str) -> ActuadorIoT | None:
        """Obtiene un actuador por su ID interno."""

    @abstractmethod
    def listar_por_planta(self, planta_id: str, solo_activos: bool = True) -> list[ActuadorIoT]:
        """Lista actuadores pertenecientes a una planta industrial."""

    @abstractmethod
    def listar_por_alerta(self, planta_id: str, tipo_alerta: str) -> list[ActuadorIoT]:
        """Lista actuadores vinculados a un tipo específico de alerta en una planta."""

    @abstractmethod
    def guardar(self, actuador: ActuadorIoT) -> ActuadorIoT:
        """Crea o actualiza un actuador IoT."""

    @abstractmethod
    def eliminar(self, actuador_id: str) -> bool:
        """Elimina un actuador IoT por su ID."""
