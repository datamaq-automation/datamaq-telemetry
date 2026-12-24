"""src/application/use_cases/registrar_linea_base.py — Alta y reemplazo de una línea de base energética (ISO 50001 §6.5)."""

from datetime import datetime, time, timezone

from src.domain.sge.exceptions import LineaBaseEnergeticaInvalidaError
from src.domain.sge.linea_base import LineaBaseEnergetica
from src.domain.sge.ports import RepositorioLineasBaseSgePort
from src.domain.telemetria.ports import RepositorioOrganizacionesPort, RepositorioTelemetriaPort


class RegistrarLineaBaseUseCase:
    """Congela una línea de base después de comprobar que el nodo existe y que la fuente es real (regla I5)."""

    def __init__(
        self,
        repo_lineas: RepositorioLineasBaseSgePort,
        repo_organizaciones: RepositorioOrganizacionesPort,
        repo_telemetria: RepositorioTelemetriaPort,
    ) -> None:
        self._lineas = repo_lineas
        self._organizaciones = repo_organizaciones
        self._telemetria = repo_telemetria

    def ejecutar(self, linea: LineaBaseEnergetica) -> LineaBaseEnergetica:
        nodos = self._organizaciones.obtener_nodos_unifilar(linea.planta_id)
        nodo = next((n for n in nodos if n.id == linea.nodo_id), None)
        if nodo is None:
            raise LineaBaseEnergeticaInvalidaError("El nodo no pertenece a la planta.")
        if linea.tipo_fuente == "telemetria":
            self._exigir_telemetria(linea, nodo.device_id)
        self._lineas.registrar(linea)
        return linea

    def _exigir_telemetria(self, linea: LineaBaseEnergetica, device_id: str | None) -> None:
        """La energía se calcula por puntas: tiene que haber lecturas el primer y el último día del período."""
        if device_id is None:
            raise LineaBaseEnergeticaInvalidaError("El nodo no tiene medidor: la fuente no puede ser telemetría.")
        desde = datetime.combine(linea.periodo_referencia_desde, time.min, tzinfo=timezone.utc)
        acumulados = self._telemetria.listar_ultimos_acumulados_por_periodo(device_id, desde=desde, granularidad="day")
        dias = {a.registrado_en.date() for a in acumulados if a.energia_activa_neta or a.energia_activa_importada}
        faltan = [d for d in (linea.periodo_referencia_desde, linea.periodo_referencia_hasta) if d not in dias]
        if faltan:
            fechas = " y ".join(d.isoformat() for d in faltan)
            raise LineaBaseEnergeticaInvalidaError(f"No hay lecturas de energía del medidor el {fechas}.")
