"""tests/helpers/alta.py — Datos maestros ficticios y ejecución de `scripts/provision_confeccionadora.py`."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

from src.domain.telemetria.entities import Organizacion

SMARTPLUS = "AABBCCDDEE01"
AUTOMATE = "AABBCCDDEE02"
ORG = Organizacion(id="org-prueba", nombre="Cliente Prueba")
PLANTA = SimpleNamespace(id="planta-prueba", nombre="Planta Prueba", organizacion_id=ORG.id)


class OrganizacionesPrueba:
    def listar_organizaciones(self):
        return [ORG]

    def obtener_por_id(self, organizacion_id):
        return ORG

    def listar_plantas(self, organizacion_id=None):
        return [PLANTA]

    def obtener_planta_por_id(self, planta_id):
        return PLANTA if planta_id == PLANTA.id else None

    def obtener_nodos_unifilar(self, planta_id):
        return []

    def obtener_zonas_planta(self, planta_id):
        return []

    def obtener_dispositivos_layout(self, planta_id):
        return []

    def obtener_instalacion_medidor(self, dispositivo_id):
        return None

    def obtener_lineas_base_planta(self, planta_id):
        return []


def correr_alta(sesiones, **kwargs):
    ruta = Path(__file__).resolve().parents[2] / "scripts" / "provision_confeccionadora.py"
    spec = importlib.util.spec_from_file_location("provision_confeccionadora", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    modulo.provisionar_planta_y_maquina(
        SMARTPLUS,
        AUTOMATE,
        ORG.nombre,
        PLANTA.nombre,
        "Maquina",
        session_factory=sesiones,
        repo_orgs=OrganizacionesPrueba(),
        **kwargs,
    )
