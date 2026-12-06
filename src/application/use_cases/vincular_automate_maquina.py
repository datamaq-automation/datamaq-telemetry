"""src/application/use_cases/vincular_automate_maquina.py — Automate y unidad de producción de una máquina (#547)."""

from src.domain.disponibilidad.entities import Maquina
from src.domain.disponibilidad.exceptions import MaquinaNoEncontradaError, VinculoAutomateInvalidoError
from src.domain.disponibilidad.ports import RepositorioMaquinasPort
from src.domain.telemetria.ports import RepositorioDispositivosPort


class VincularAutomateMaquinaUseCase:
    def __init__(self, repo_maquinas: RepositorioMaquinasPort, repo_dispositivos: RepositorioDispositivosPort) -> None:
        self.repo_maquinas = repo_maquinas
        self.repo_dispositivos = repo_dispositivos

    def ejecutar(self, maquina_id: str, automate_dispositivo_id: str, unidad: str | None = None) -> Maquina:
        """Idempotente. No reemplaza un Automate ya vinculado. Sin `unidad` se conserva la declarada."""
        maquina = self.repo_maquinas.obtener_por_id(maquina_id)
        if maquina is None:
            raise MaquinaNoEncontradaError(f"Máquina '{maquina_id}' no encontrada.")
        if maquina.automate_dispositivo_id not in (None, automate_dispositivo_id):
            raise VinculoAutomateInvalidoError("La máquina ya tiene otro Automate vinculado.")
        ocupante = self.repo_maquinas.obtener_por_automate_id(automate_dispositivo_id)
        if ocupante is not None and ocupante.id != maquina.id:
            raise VinculoAutomateInvalidoError(f"El Automate ya está vinculado a la máquina '{ocupante.nombre}'.")
        self._exigir_misma_planta(maquina, automate_dispositivo_id)
        nueva_unidad = unidad or maquina.unidad_produccion
        if (maquina.automate_dispositivo_id, maquina.unidad_produccion) == (automate_dispositivo_id, nueva_unidad):
            return maquina
        maquina.automate_dispositivo_id = automate_dispositivo_id
        maquina.unidad_produccion = nueva_unidad
        return self.repo_maquinas.guardar(maquina)

    def _exigir_misma_planta(self, maquina: Maquina, automate_dispositivo_id: str) -> None:
        medidor = self.repo_dispositivos.obtener_por_id(maquina.dispositivo_id)
        automate = self.repo_dispositivos.obtener_por_id(automate_dispositivo_id)
        if medidor is None or automate is None or not medidor.planta_id or automate.planta_id != medidor.planta_id:
            raise VinculoAutomateInvalidoError("El Automate y el medidor de la máquina deben estar en la misma planta.")
