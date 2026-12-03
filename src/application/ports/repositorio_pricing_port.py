"""src/application/ports/repositorio_pricing_port.py — Puerto de lectura de estructura de pricing y WBS."""

from abc import ABC, abstractmethod
from typing import Any


class RepositorioPricingPort(ABC):
    """Puerto para acceder a la estructura de precios, sub-ítems WBS y viáticos comerciales."""

    @abstractmethod
    def obtener_configuracion(self) -> dict[str, Any]:
        """Carga y retorna el diccionario de configuración de pricing y WBS comercial."""
        ...
