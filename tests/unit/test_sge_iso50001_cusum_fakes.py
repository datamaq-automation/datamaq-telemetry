"""tests/unit/test_sge_iso50001_cusum_fakes.py — Tests con fakes para ISO 50001 y CUSUM sin datos inventados."""

from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace

import pdfplumber

from src.application.use_cases.consultar_ahorros_cusum import ConsultarAhorrosCusumUseCase
from src.application.use_cases.consultar_costo_estimado import ConsultarCostoEstimadoUseCase
from src.application.use_cases.generar_reporte_ejecutivo_sge import GenerarReporteEjecutivoIso50001UseCase
from src.domain.sge.entities import FacturaDistribuidora
from src.domain.telemetria.value_objects import TipoNodoUnifilar
from src.infrastructure.pdf.generador_reporte_iso50001 import generar_pdf_reporte_iso50001


class _FakeOrgRepo:
    def __init__(self, *, con_factura: bool = True) -> None:
        self._con_factura = con_factura

    def obtener_planta_por_id(self, planta_id: str):
        return SimpleNamespace(id=planta_id, nombre="Planta Fake", organizacion_id="org-fake")

    def obtener_lineas_base_planta(self, planta_id: str):
        return [
            {
                "id": "enb-fake-1",
                "nombre": "EnB Base 2025",
                "nodoId": "nodo-acometida-1",
                "nodoNombre": "Acometida Principal",
                "sec_referencia_kwh_unidad": 2.0,
                "potencia_base_kw": 5.0,
                "periodoReferenciaDesde": "2025-01-01T00:00:00Z",
                "periodoReferenciaHasta": "2025-12-31T23:59:59Z",
                "congeladaEn": "2026-01-01T00:00:00Z",
                "activa": True,
            }
        ]

    def obtener_facturas_planta(self, planta_id: str):
        if not self._con_factura:
            return []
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
        return [
            SimpleNamespace(
                id="nodo-acometida-1",
                nombre="Acometida Principal",
                tipo=TipoNodoUnifilar.ACOMETIDA,
                parent_id=None,
                device_id="dev-1",
                distribuidora="EDENOR",
                orden=0,
            )
        ]


class _FakeDispositivosRepo:
    def listar(self, planta_id: str | None = None):
        return [SimpleNamespace(id="dev-1")]


class _FakeTelemetriaRepo:
    def __init__(self, lecturas: list[SimpleNamespace]) -> None:
        self._lecturas = lecturas

    def listar_ultimos_acumulados_por_periodo(self, dispositivo_id: str, desde: datetime, granularidad: str = "day"):
        return self._lecturas

    def listar_energias(self, dispositivo_id: str, limite: int = 5000, desde: datetime | None = None):
        return []

    def obtener_ultimas_instantaneas_por_dispositivos(self, dispositivos_ids: list[str]):
        return {}

    def listar_energias_agregadas(
        self, dispositivo_id: str, granularidad: str = "month", desde: datetime | None = None
    ):
        return []

    def obtener_resumen_energia_ventana(self, dispositivo_id: str, desde: datetime, hasta: datetime):
        return SimpleNamespace(
            energia_kwh=500.0,
            energia_punta_kwh=150.0,
            energia_resto_kwh=200.0,
            energia_valle_kwh=150.0,
            potencia_max_kw=40.0,
        )


class _FakeAutomateRepo:
    def __init__(self, lecturas: list[SimpleNamespace]) -> None:
        self._lecturas = lecturas

    def listar_por_ventana(self, dispositivo_id: str, desde: datetime, hasta: datetime):
        return self._lecturas


class _FakePlanesRepo:
    def listar_por_planta(self, planta_id: str):
        return []


def test_cusum_e_iso_desde_telemetry_energy_y_automate_calculan_enpi_por_unidad():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 3, 23, 59, tzinfo=timezone.utc)
    telemetria = _FakeTelemetriaRepo(
        [
            SimpleNamespace(
                registrado_en=datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc),
                energia_activa_importada=SimpleNamespace(kwh=1000.0),
                energia_activa_neta=None,
            ),
            SimpleNamespace(
                registrado_en=datetime(2026, 3, 2, 23, 0, tzinfo=timezone.utc),
                energia_activa_importada=SimpleNamespace(kwh=1300.0),
                energia_activa_neta=None,
            ),
            SimpleNamespace(
                registrado_en=datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc),
                energia_activa_importada=SimpleNamespace(kwh=1600.0),
                energia_activa_neta=None,
            ),
        ]
    )
    automate = _FakeAutomateRepo(
        [
            SimpleNamespace(canal=1, t_utc=datetime(2026, 3, 1, 8, 0, tzinfo=timezone.utc), acumulado=100),
            SimpleNamespace(canal=1, t_utc=datetime(2026, 3, 3, 18, 0, tzinfo=timezone.utc), acumulado=400),
        ]
    )
    uc_cusum = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=_FakeOrgRepo(),
        repo_telemetria=telemetria,
        repo_dispositivos=_FakeDispositivosRepo(),
        repo_produccion_automate=automate,
    )
    res = uc_cusum.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert res.enpi_tipo == "energia_por_unidad"
    assert res.enpi_unidad == "kWh/unidad"
    assert res.enpi_valor == 2.0  # 600 kWh / 300 unidades
    assert res.huecos == []
    assert res.distribuidora == "EDENOR"
    assert res.tarifa == "T3-MT"
    assert "EDENOR" in (res.detalle_tarifa or "")
    assert "T3-MT" in (res.detalle_tarifa or "")


def test_cusum_informa_huecos_sin_completar_dias_faltantes():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 4, 23, 59, tzinfo=timezone.utc)
    # Falta 2026-03-02 y 2026-03-03
    telemetria = _FakeTelemetriaRepo(
        [
            SimpleNamespace(
                registrado_en=datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc),
                energia_activa_importada=SimpleNamespace(kwh=1000.0),
                energia_activa_neta=None,
            ),
            SimpleNamespace(
                registrado_en=datetime(2026, 3, 4, 23, 0, tzinfo=timezone.utc),
                energia_activa_importada=SimpleNamespace(kwh=1250.0),
                energia_activa_neta=None,
            ),
        ]
    )
    uc = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=_FakeOrgRepo(),
        repo_telemetria=telemetria,
        repo_dispositivos=_FakeDispositivosRepo(),
        repo_produccion_automate=_FakeAutomateRepo([]),
    )
    res = uc.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert any("2026-03-02" in h for h in res.huecos)
    assert any("2026-03-03" in h for h in res.huecos)
    assert res.enpi_tipo == "solo_energia"
    assert res.enpi_unidad == "kWh"
    assert res.enpi_valor == 250.0


def test_sin_datos_telemetria_devuelve_sin_datos_y_huecos_en_lugar_de_inventar():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 2, 23, 59, tzinfo=timezone.utc)
    uc = GenerarReporteEjecutivoIso50001UseCase(
        repo_org=_FakeOrgRepo(),
        repo_planes=_FakePlanesRepo(),
        repo_telemetria=_FakeTelemetriaRepo([]),
        repo_dispositivos=_FakeDispositivosRepo(),
        repo_produccion_automate=_FakeAutomateRepo([]),
    )
    reporte = uc.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert reporte.enpi_tipo == "sin_datos"
    assert reporte.enpi_valor is None
    assert len(reporte.huecos) >= 1
    assert reporte.ahorros_cusum is not None
    assert reporte.ahorros_cusum.enpi_tipo == "sin_datos"
    assert reporte.distribuidora == "EDENOR"
    assert reporte.tarifa == "T3-MT"

    pdf_bytes = generar_pdf_reporte_iso50001(reporte)
    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        texto = "\n".join(p.extract_text() or "" for p in pdf.pages)
    assert "EDENOR" in texto
    assert "T3-MT" in texto
    assert "[HUECO]" in texto


def test_costo_estimado_incluye_distribuidora_y_tarifa():
    class _FakeConsultarTelemetria:
        def listar_energia_agregada(self, dispositivo_id: str, granularidad: str, zona: str, dias: int):
            return []

    uc = ConsultarCostoEstimadoUseCase(
        repo_organizaciones=_FakeOrgRepo(),
        repo_telemetria=_FakeTelemetriaRepo([]),
        consultar_telemetria=_FakeConsultarTelemetria(),  # type: ignore[arg-type]
    )
    res = uc.ejecutar(planta_id="planta-1")
    assert res.distribuidora == "EDENOR"
    assert res.tarifa == "T3-MT"
    assert "EDENOR" in (res.detalle_tarifa or "")
    assert "T3-MT" in (res.detalle_tarifa or "")
