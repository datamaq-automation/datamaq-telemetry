"""src/application/use_cases/listar_dispositivos_nilm.py — Dispositivos que entran al pipeline NILM.

Un medidor entra al NILM diario cuando tiene al menos una carga activa con firma `CONFIRMADA`.
La confirmación de un operador es el gate: sin ella no hay firma en el catálogo de datamaq-ml,
y no tiene sentido desagregar. Solo lectura.
"""

from src.domain.cargas.ports import RepositorioCargasPort
from src.domain.cargas.value_objects import OrigenFirma


class ListarDispositivosNilmUseCase:
    def __init__(self, cargas: RepositorioCargasPort) -> None:
        self.cargas = cargas

    def ejecutar(self) -> tuple[str, ...]:
        """Device ids, sin repetir y ordenados, con al menos una carga activa CONFIRMADA."""
        ids = {
            carga.dispositivo_id
            for carga in self.cargas.listar()
            if carga.activa and carga.firma is not None and carga.firma.origen == OrigenFirma.CONFIRMADA
        }
        return tuple(sorted(ids))
