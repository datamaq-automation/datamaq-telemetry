"""tests/fakes/sge_iso50001.py — Dobles de las fuentes del reporte ISO 50001."""

from datetime import datetime
from types import SimpleNamespace

from src.domain.sge.entities import FacturaDistribuidora
from src.domain.telemetria.value_objects import TipoNodoUnifilar


def lectura_energia(dt: datetime, kwh: float) -> SimpleNamespace:
    return SimpleNamespace(
        registrado_en=dt,
        energia_activa_importada=SimpleNamespace(kwh=kwh),
        energia_activa_neta=None,
    )


class FakeOrgRepo:
    def __init__(
        self,
        *,
        nodos: list[SimpleNamespace] | None = None,
        sec_referencia: float | None = 2.0,
        potencia_base_kw: float | None = 5.0,
        con_fechas_enb: bool = True,
    ) -> None:
        self._sec_referencia = sec_referencia
        self._potencia_base_kw = potencia_base_kw
        self._con_fechas_enb = con_fechas_enb
        self._nodos = (
            [
                SimpleNamespace(
                    id="nodo-acometida-1",
                    nombre="Acometida Principal",
                    tipo=TipoNodoUnifilar.ACOMETIDA,
                    parent_id=None,
                    device_id="dev-frontera",
                    distribuidora="EDENOR",
                    orden=0,
                    es_pasante=False,
                )
            ]
            if nodos is None
            else nodos
        )

    def obtener_planta_por_id(self, planta_id: str):
        return SimpleNamespace(id=planta_id, nombre="Planta Fake", organizacion_id="org-fake")

    def obtener_lineas_base_planta(self, planta_id: str):
        enb: dict[str, object] = {
            "id": "enb-fake-1",
            "nombre": "EnB Base 2025",
            "nodoId": "nodo-acometida-1",
            "nodoNombre": "Acometida Principal",
            "activa": True,
        }
        if self._sec_referencia is not None:
            enb["sec_referencia_kwh_unidad"] = self._sec_referencia
        if self._potencia_base_kw is not None:
            enb["potencia_base_kw"] = self._potencia_base_kw
        if self._con_fechas_enb:
            enb["periodo_referencia_desde"] = "2025-01-01T00:00:00Z"
            enb["periodo_referencia_hasta"] = "2025-12-31T23:59:59Z"
            enb["congelada_en"] = "2026-01-01T00:00:00Z"
        return [enb]

    def obtener_facturas_planta(self, planta_id: str):
        return [
            FacturaDistribuidora(
                id="fac-fake-1",
                planta_id=planta_id,
                periodo="2026-03",
                proveedor="EDENOR",
                tipo_dato="energia",
                numero_factura="0001-00001234",
                importe_total_ars=150000.0,
                tarifa="T3-MT",
                energia_activa_punta_kwh=300.0,
                energia_activa_resto_kwh=400.0,
                energia_activa_valle_kwh=300.0,
                energia_activa_total_kwh=1000.0,
            )
        ]

    def obtener_nodos_unifilar(self, planta_id: str):
        return self._nodos


class FakeDispositivosRepo:
    def __init__(self, ids: list[str] | None = None) -> None:
        self._ids = ids or ["dev-frontera"]

    def listar(self, planta_id: str | None = None):
        return [SimpleNamespace(id=dev_id) for dev_id in self._ids]


class FakeTelemetriaRepo:
    def __init__(self, lecturas_por_dispositivo: dict[str, list[SimpleNamespace]]) -> None:
        self._lecturas = lecturas_por_dispositivo

    def listar_ultimos_acumulados_por_periodo(self, dispositivo_id: str, desde: datetime, granularidad: str = "day"):
        return self._lecturas.get(dispositivo_id, [])

    def listar_energias(self, dispositivo_id: str, limite: int = 5000, desde: datetime | None = None):
        return []

    def obtener_ultimas_instantaneas_por_dispositivos(self, dispositivos_ids: list[str]):
        return {}
