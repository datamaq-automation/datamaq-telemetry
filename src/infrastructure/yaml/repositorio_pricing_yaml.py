# src/infrastructure/yaml/repositorio_pricing_yaml.py
"""Repositorio desacoplado para la lectura de la estructura de pricing y WBS privada."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import structlog
import yaml

from src.application.ports.repositorio_pricing_port import RepositorioPricingPort
from src.infrastructure.settings.config import get_settings

logger = structlog.get_logger(__name__)


class RepositorioPricingYaml(RepositorioPricingPort):
    """Lector de la configuración de pricing y WBS comercial."""

    def __init__(
        self,
        data_dir: str | Path | None = None,
        config_path: str | Path | None = None,
    ) -> None:
        settings = get_settings()
        if config_path is not None:
            self._config_path: Path | None = Path(config_path)
        elif settings.PRICING_CONFIG_PATH:
            self._config_path = Path(settings.PRICING_CONFIG_PATH)
        else:
            self._config_path = None

        if data_dir is not None:
            self._data_dir = Path(data_dir)
        elif self._config_path is not None:
            self._data_dir = self._config_path.parent
        else:
            # Por defecto: data/ en la raíz de datamaq-telemetry
            raiz = Path(__file__).resolve().parent.parent.parent.parent
            self._data_dir = raiz / "data"

    def _resolver_ruta_archivo(self) -> Path:
        if self._config_path is not None:
            return self._config_path
        return self._data_dir / "pricing_structure.yaml"

    def obtener_configuracion(self) -> dict[str, Any]:
        """Carga el archivo pricing_structure.yaml o devuelve un esquema por defecto."""
        ruta = self._resolver_ruta_archivo()
        if not ruta.is_file():
            return self._configuracion_por_defecto()

        try:
            with open(ruta, encoding="utf-8") as f:
                data = yaml.safe_load(f)
                return data if isinstance(data, dict) else self._configuracion_por_defecto()
        except Exception as exc:
            logger.warning("pricing_yaml_carga_fallida", ruta=str(ruta), error=str(exc))
            return self._configuracion_por_defecto()

    @staticmethod
    def _configuracion_por_defecto() -> dict[str, Any]:
        """Configuración mínima y segura para tests unitarios o arranque sin data/."""
        return {
            "config": {
                "currency": "ARS",
                "show_public_prices": False,
                "resumen_whatsapp": {
                    "condiciones": [
                        "Póliza AP/ART al día en Federación Patronal Seguros.",
                        "Hardware por compra directa a Powermeter SAS a precio de lista.",
                        "Entrega formal con Acta de Puesta en Marcha y alta en la plataforma DataMaq.",
                    ]
                },
            },
            "viaticos_zonas": {
                "base_general_gba_norte_ars": 50000,
                "zona_norte_eje_panamericana": {
                    "nombre": "Zona Norte (Eje Panamericana)",
                    "cp_list": ["1619", "1625", "1629", "1648", "1661"],
                    "tarifa_ars": 45000,
                },
            },
            "wbs_subitems": {
                "instalacion_estandar_medidor": {
                    "codigo": "b",
                    "nombre": "Montaje y Conexionado de Medidor Powermeter",
                    "descripcion": "Instalación en riel DIN y conexión de tensión y corriente.",
                    "tarifa_ars": 180000,
                },
                "canalizacion_adicional": {
                    "codigo": "c",
                    "nombre": "Tendido de Canalizaciones y Cañería",
                    "descripcion": "Cañería rígida o flexible para cables de señal.",
                    "tarifa_ars": 75000,
                },
                "puesta_en_marcha_cloud": {
                    "codigo": "e",
                    "nombre": "Configuración de Red y Alta en Plataforma",
                    "descripcion": "Alineación de fases, comprobación de tramas MQTT y alta.",
                    "tarifa_ars": 95000,
                },
            },
            "relevamiento_inicial": {
                "diagnostico_base_ars": 55000,
            },
        }
