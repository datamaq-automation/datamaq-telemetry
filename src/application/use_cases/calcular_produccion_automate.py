"""src/application/use_cases/calcular_produccion_automate.py — Producción de un Automate en una ventana (#546).

La fuente es solo el acumulado total del equipo (`data/up`). No suma `produccion_automate` (conteo legado por
flancos de `inst/io`): son dos medidas de lo mismo y sumarlas contaría dos veces.
"""

from datetime import datetime

from src.domain.automate.entities import LecturaVariableAutomate
from src.domain.automate.ports import RepositorioLecturasVariableAutomatePort
from src.domain.automate.produccion import (
    DetalleProduccion,
    ProduccionDerivada,
    calcular_detalle,
    calcular_produccion,
    ultima_del_contador,
)
from src.domain.automate.value_objects import VariablesAutomate


class CalcularProduccionAutomateUseCase:
    def __init__(self, repo: RepositorioLecturasVariableAutomatePort, variables: VariablesAutomate) -> None:
        self.repo = repo
        self.variables = variables

    def ejecutar(self, dispositivo_id: str, desde: datetime, hasta: datetime) -> ProduccionDerivada:
        """Producción en `[desde, hasta)`. La autorización por organización es de quien lo exponga."""
        lecturas = self.repo.listar_para_produccion(dispositivo_id, self.variables.total, desde, hasta)
        return calcular_produccion(lecturas, desde)

    def detallar(self, dispositivo_id: str, desde: datetime, hasta: datetime) -> DetalleProduccion:
        """Lo mismo que `ejecutar`, con la serie por día y lo necesario para informar huecos."""
        lecturas = self.repo.listar_para_produccion(dispositivo_id, self.variables.total, desde, hasta)
        return calcular_detalle(lecturas, desde)

    def ultima_lectura(self, dispositivo_id: str) -> LecturaVariableAutomate | None:
        """Última lectura del contador total, de cualquier fecha."""
        return ultima_del_contador(self.repo.listar_ultimas(dispositivo_id, self.variables.total))
