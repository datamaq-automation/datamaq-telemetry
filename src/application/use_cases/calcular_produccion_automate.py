"""src/application/use_cases/calcular_produccion_automate.py — Producción de un Automate en una ventana (#546).

La fuente es solo el acumulado total del equipo (`data/up`). No suma `produccion_automate` (conteo legado por
flancos de `inst/io`): son dos medidas de lo mismo y sumarlas contaría dos veces.
"""

from datetime import datetime

from src.domain.automate.ports import RepositorioLecturasVariableAutomatePort
from src.domain.automate.produccion import ProduccionDerivada, calcular_produccion
from src.domain.automate.value_objects import VariablesAutomate


class CalcularProduccionAutomateUseCase:
    def __init__(self, repo: RepositorioLecturasVariableAutomatePort, variables: VariablesAutomate) -> None:
        self.repo = repo
        self.variables = variables

    def ejecutar(self, dispositivo_id: str, desde: datetime, hasta: datetime) -> ProduccionDerivada:
        """Producción en `[desde, hasta)`. La autorización por organización es de quien lo exponga (#547)."""
        lecturas = self.repo.listar_para_produccion(dispositivo_id, self.variables.total, desde, hasta)
        return calcular_produccion(lecturas, desde)
