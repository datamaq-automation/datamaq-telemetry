"""src/domain/sge/ports.py."""

from abc import ABC, abstractmethod

from src.domain.sge.entities import ArticuloSge, FacturaDistribuidora, RegistroCapacitacionSge
from src.domain.sge.linea_base import LineaBaseEnergetica
from src.domain.sge.plan_accion import PlanAccionEnergetico


class ParserFacturaDistribuidoraPort(ABC):
    """Puerto para extraer los campos estructurados de una factura de distribuidora en PDF."""

    @abstractmethod
    def parsear(self, ruta_pdf: str, planta_id: str) -> FacturaDistribuidora:
        """Extrae los campos de la factura. Lanza FacturaDistribuidoraIlegibleError si no puede
        extraer alguno de los campos obligatorios (período, energía o potencia)."""
        ...


class RepositorioDocumentacionSgePort(ABC):
    """Puerto para la persistencia y consulta de documentación del SGE."""

    @abstractmethod
    def listar_todos(self) -> list[ArticuloSge]:
        """Retorna todos los artículos de documentación SGE disponibles."""
        ...

    @abstractmethod
    def listar_por_rol(self, rol: str) -> list[ArticuloSge]:
        """Retorna los artículos de documentación SGE visibles para el rol dado."""
        ...

    @abstractmethod
    def obtener_por_id(self, articulo_id: str) -> ArticuloSge | None:
        """Obtiene un artículo de documentación SGE por su identificador único."""
        ...


class RepositorioRegistroCapacitacionesSgePort(ABC):
    """Puerto para el registro y auditoría de evidencias de capacitación (ISO 50001 §7.2)."""

    @abstractmethod
    def registrar(self, registro: RegistroCapacitacionSge) -> None:
        """Persiste un nuevo registro de capacitación completada."""
        ...

    @abstractmethod
    def listar_por_usuario(self, usuario_id: str) -> list[RegistroCapacitacionSge]:
        """Retorna las capacitaciones registradas por un usuario específico."""
        ...

    @abstractmethod
    def obtener_por_usuario_y_articulo(self, usuario_id: str, articulo_id: str) -> RegistroCapacitacionSge | None:
        """Obtiene el registro de capacitación de un usuario para un artículo puntual."""
        ...

    @abstractmethod
    def listar_por_organizacion(self, organizacion_id: str) -> list[RegistroCapacitacionSge]:
        """Retorna las capacitaciones registradas para una organización específica."""
        ...

    @abstractmethod
    def listar_todos(self) -> list[RegistroCapacitacionSge]:
        """Retorna todas las capacitaciones registradas para auditoría."""
        ...


class RepositorioPlanesAccionSgePort(ABC):
    """Puerto para la persistencia y consulta de planes de acción energéticos (ISO 50001 §6.2)."""

    @abstractmethod
    def guardar(self, plan: PlanAccionEnergetico) -> PlanAccionEnergetico:
        """Persiste o actualiza un plan de acción energético."""
        ...

    @abstractmethod
    def obtener_por_id(self, plan_id: str) -> PlanAccionEnergetico | None:
        """Obtiene un plan de acción por su identificador único."""
        ...

    @abstractmethod
    def listar_por_planta(self, planta_id: str, estado: str | None = None) -> list[PlanAccionEnergetico]:
        """Lista los planes de acción de una planta, filtrando opcionalmente por estado PDCA."""
        ...


class RepositorioLineasBaseSgePort(ABC):
    """Puerto de líneas de base energéticas. Solo agrega y reemplaza: una línea congelada no se edita."""

    @abstractmethod
    def registrar(self, linea: LineaBaseEnergetica) -> None:
        """Guarda la línea como vigente. Si trae `reemplaza_a_id`, esa deja de serlo en la misma transacción.

        Lanza LineaBaseEnergeticaEnConflictoError si el nodo ya tiene otra vigente.
        """
        ...

    @abstractmethod
    def listar_por_planta(self, planta_id: str) -> list[LineaBaseEnergetica]:
        """Todas las líneas de la planta: primero las vigentes y, dentro de cada grupo, la más reciente."""
        ...
