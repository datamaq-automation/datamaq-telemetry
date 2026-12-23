"""tests/unit/test_sge_iso50001_cusum_fakes.py — Tests con fakes para ISO 50001 y CUSUM sin datos inventados."""

from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace

import pdfplumber
import pytest

from src.application.use_cases.calcular_produccion_automate import CalcularProduccionAutomateUseCase
from src.application.use_cases.consultar_ahorros_cusum import (
    ConsultarAhorrosCusumUseCase,
    LineaBaseInvalidaError,
)
from src.application.use_cases.consultar_costo_estimado import ConsultarCostoEstimadoUseCase
from src.application.use_cases.generar_reporte_ejecutivo_sge import GenerarReporteEjecutivoIso50001UseCase
from src.domain.automate.entities import LecturaVariableAutomate
from src.domain.automate.value_objects import VariablesAutomate
from src.domain.telemetria.value_objects import TipoNodoUnifilar
from src.infrastructure.pdf.generador_reporte_iso50001 import generar_pdf_reporte_iso50001
from tests.fakes.sge_iso50001 import FakeDispositivosRepo, FakeOrgRepo, FakeTelemetriaRepo, lectura_energia


def _automate(lecturas: list[LecturaVariableAutomate]) -> CalcularProduccionAutomateUseCase:
    """El cálculo real de producción sobre las lecturas del contador total de `dev-frontera`."""

    class _Repo:
        def listar_para_produccion(self, dispositivo_id: str, variable_id: int, desde: datetime, hasta: datetime):
            return [x for x in lecturas if x.dispositivo_id == dispositivo_id and x.t_utc < hasta]

    return CalcularProduccionAutomateUseCase(_Repo(), VariablesAutomate())  # type: ignore[arg-type]


def _contador(t_utc: datetime, valor: float) -> LecturaVariableAutomate:
    return LecturaVariableAutomate("dev-frontera", 101, t_utc, valor, t_utc)


class _FakePlanesRepo:
    def listar_por_planta(self, planta_id: str):
        return []


def test_caso_1_una_sola_lectura_en_ventana_es_hueco_no_consumo():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 1, 23, 59, tzinfo=timezone.utc)
    telemetria = FakeTelemetriaRepo(
        {"dev-frontera": [lectura_energia(datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc), 15000.0)]}
    )
    uc = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(),
        produccion=_automate([]),
    )
    res = uc.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert res.enpi_tipo == "sin_datos"
    assert res.enpi_valor is None
    assert res.ahorro_total_kwh is None
    assert res.ahorro_porcentual is None
    assert res.es_mejora is None
    assert res.puntos_cusum == []
    assert any("punta" in h.lower() for h in res.huecos)


def test_caso_2_primer_dia_sin_borde_anterior_es_hueco_no_cero():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 3, 23, 59, tzinfo=timezone.utc)
    telemetria = FakeTelemetriaRepo(
        {
            "dev-frontera": [
                lectura_energia(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 1000.0),
                lectura_energia(datetime(2026, 3, 2, 23, 0, tzinfo=timezone.utc), 1300.0),
                lectura_energia(datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc), 1600.0),
            ]
        }
    )
    uc = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(),
        produccion=_automate([]),
    )
    res = uc.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert any("2026-03-01" in h for h in res.huecos)
    assert any("punta" in h.lower() for h in res.huecos)
    assert res.ahorro_total_kwh is None
    assert res.es_mejora is None


def test_caso_3_unifilar_jerarquico_usa_solo_medidor_frontera_sin_doble_conteo():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 3, 23, 59, tzinfo=timezone.utc)
    nodos = [
        SimpleNamespace(
            id="nodo-raiz",
            nombre="Acometida General",
            tipo=TipoNodoUnifilar.ACOMETIDA,
            parent_id=None,
            device_id="dev-frontera",
            distribuidora="EDENOR",
            orden=0,
            es_pasante=False,
        ),
        SimpleNamespace(
            id="nodo-sub",
            nombre="Submedidor Linea 1",
            tipo=TipoNodoUnifilar.SECCIONAL,
            parent_id="nodo-raiz",
            device_id="dev-sub",
            distribuidora=None,
            orden=1,
            es_pasante=False,
        ),
    ]
    telemetria = FakeTelemetriaRepo(
        {
            "dev-frontera": [
                lectura_energia(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 1000.0),
                lectura_energia(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 1200.0),
                lectura_energia(datetime(2026, 3, 2, 23, 0, tzinfo=timezone.utc), 1400.0),
                lectura_energia(datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc), 1600.0),
            ],
            "dev-sub": [
                lectura_energia(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 500.0),
                lectura_energia(datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc), 800.0),
            ],
        }
    )
    automate = _automate(
        [
            _contador(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 100),
            _contador(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 200),
            _contador(datetime(2026, 3, 2, 23, 0, tzinfo=timezone.utc), 300),
            _contador(datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc), 400),
        ]
    )
    uc = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(nodos=nodos),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(["dev-frontera", "dev-sub"]),
        produccion=automate,
    )
    res = uc.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert res.enpi_tipo == "energia_por_unidad"
    assert res.enpi_valor == 2.0  # Solo 600 kWh de dev-frontera / 300 u, nunca 900 kWh
    assert res.enpi_unidad == "kWh/unidad"
    assert res.huecos == []
    assert len(res.puntos_cusum) == 3
    assert res.ahorro_total_kwh is not None
    assert res.es_mejora is not None

    # Sin medidor de frontera definido: sin total y con hueco explícito
    uc_sin_frontera = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(nodos=[]),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(["dev-frontera"]),
        produccion=automate,
    )
    res_sin = uc_sin_frontera.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert res_sin.enpi_tipo == "sin_datos"
    assert res_sin.ahorro_total_kwh is None
    assert res_sin.es_mejora is None
    assert any("frontera" in h.lower() for h in res_sin.huecos)


def test_caso_4_corte_de_datos_antes_de_hasta_no_inventa_mejora():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 5, 23, 59, tzinfo=timezone.utc)
    telemetria = FakeTelemetriaRepo(
        {
            "dev-frontera": [
                lectura_energia(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 1000.0),
                lectura_energia(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 1200.0),
                lectura_energia(datetime(2026, 3, 2, 23, 0, tzinfo=timezone.utc), 1400.0),
            ]
        }
    )
    uc = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(),
        produccion=_automate([]),
    )
    res = uc.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert res.enpi_tipo == "sin_datos"
    assert res.ahorro_total_kwh is None
    assert res.ahorro_porcentual is None
    assert res.es_mejora is None
    assert any("final" in h.lower() for h in res.huecos)
    assert any("2026-03-05" in h for h in res.huecos)


def test_caso_5_sin_produccion_y_enb_con_sec_no_inventa_cero_ni_ahorro():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 2, 23, 59, tzinfo=timezone.utc)
    telemetria = FakeTelemetriaRepo(
        {
            "dev-frontera": [
                lectura_energia(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 1000.0),
                lectura_energia(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 1300.0),
                lectura_energia(datetime(2026, 3, 2, 23, 0, tzinfo=timezone.utc), 1600.0),
            ]
        }
    )
    uc = GenerarReporteEjecutivoIso50001UseCase(
        repo_org=FakeOrgRepo(sec_referencia=2.0),
        repo_planes=_FakePlanesRepo(),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(),
        produccion=_automate([]),
    )
    reporte = uc.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert reporte.enpi_tipo == "solo_energia"
    assert reporte.enpi_valor == 600.0
    assert reporte.enpi_unidad == "kWh"
    assert reporte.ahorros_cusum is not None
    assert reporte.ahorros_cusum.ahorro_total_kwh is None
    assert reporte.ahorros_cusum.ahorro_porcentual is None
    assert reporte.ahorros_cusum.es_mejora is None
    assert reporte.ahorros_cusum.puntos_cusum == []
    assert reporte.distribuidora == "EDENOR"
    assert reporte.tarifa == "T3-MT"

    pdf_bytes = generar_pdf_reporte_iso50001(reporte)
    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        texto = "\n".join(p.extract_text() or "" for p in pdf.pages)
    assert "EDENOR" in texto
    assert "T3-MT" in texto
    assert "SIN DATOS" in texto


def test_caso_6_delta_multidia_no_se_carga_a_un_solo_dia_todos_son_hueco():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 4, 23, 59, tzinfo=timezone.utc)
    # 03-02 y 03-03 sin lecturas; 03-04 tiene lectura pero no tiene borde 03-03
    telemetria = FakeTelemetriaRepo(
        {
            "dev-frontera": [
                lectura_energia(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 1000.0),
                lectura_energia(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 1200.0),
                lectura_energia(datetime(2026, 3, 4, 23, 0, tzinfo=timezone.utc), 1800.0),
            ]
        }
    )
    automate = _automate(
        [
            _contador(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 100),
            _contador(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 250),
            _contador(datetime(2026, 3, 4, 23, 0, tzinfo=timezone.utc), 500),
        ]
    )
    uc = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(sec_referencia=0.0, potencia_base_kw=10.0),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(),
        produccion=automate,
    )
    res = uc.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    fechas_puntos = [p.fecha for p in res.puntos_cusum]
    assert fechas_puntos == ["2026-03-01"]
    assert res.puntos_cusum[0].energia_real_kwh == 200.0
    assert any("2026-03-02" in h for h in res.huecos)
    assert any("2026-03-03" in h for h in res.huecos)
    assert any("2026-03-04" in h for h in res.huecos)


def test_punto_1_automate_una_lectura_o_retroceso_es_hueco_y_el_reinicio_se_cuenta():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 1, 23, 59, tzinfo=timezone.utc)
    telemetria = FakeTelemetriaRepo(
        {
            "dev-frontera": [
                lectura_energia(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 1000.0),
                lectura_energia(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 1200.0),
            ]
        }
    )

    # Una sola lectura en ventana -> hueco, nunca producción
    uc_una = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(),
        produccion=_automate([_contador(datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc), 500)]),
    )
    res_una = uc_una.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert res_una.enpi_tipo == "solo_energia"
    assert res_una.ahorro_total_kwh is None
    assert res_una.es_mejora is None
    assert any("automate" in h.lower() for h in res_una.huecos)

    def _con_contador(antes: float, despues: float):
        return ConsultarAhorrosCusumUseCase(
            repo_organizaciones=FakeOrgRepo(),
            repo_telemetria=telemetria,
            repo_dispositivos=FakeDispositivosRepo(),
            produccion=_automate(
                [
                    _contador(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), antes),
                    _contador(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), despues),
                ]
            ),
        ).ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)

    # Reinicio desde cero: cuenta lo posterior, como el resumen, y avisa que falta el tramo previo
    reinicio = _con_contador(500, 100)
    assert (reinicio.enpi_tipo, reinicio.enpi_valor) == ("energia_por_unidad", 2.0)
    assert any("reinició" in h for h in reinicio.huecos)

    # Retroceso parcial: no se sabe cuánto se produjo -> hueco, nunca producción
    retroceso = _con_contador(500, 450)
    assert retroceso.enpi_tipo == "solo_energia"
    assert retroceso.ahorro_total_kwh is None
    assert any("retrocedió" in h for h in retroceso.huecos)


def test_punto_2_enb_invalida_sin_defaults_informa_hueco_y_no_calcula_ahorro():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 1, 23, 59, tzinfo=timezone.utc)
    telemetria = FakeTelemetriaRepo(
        {
            "dev-frontera": [
                lectura_energia(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 1000.0),
                lectura_energia(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 1200.0),
            ]
        }
    )
    uc_sin_fechas = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(con_fechas_enb=False),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(),
        produccion=_automate([]),
    )
    with pytest.raises(LineaBaseInvalidaError):
        uc_sin_fechas._resolver_enb("planta-1", None)

    res = uc_sin_fechas.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert res.ahorro_total_kwh is None
    assert res.ahorro_porcentual is None
    assert res.es_mejora is None
    assert res.puntos_cusum == []
    assert any("enb" in h.lower() or "periodo_referencia" in h.lower() for h in res.huecos)


def test_punto_3_cusum_diaria_usa_horas_y_omite_si_sec_sin_prod_diaria():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 4, 23, 59, tzinfo=timezone.utc)
    # Días con ambos bordes: 03-01 y 03-04 (faltan 03-02 y 03-03)
    telemetria = FakeTelemetriaRepo(
        {
            "dev-frontera": [
                lectura_energia(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 1000.0),
                lectura_energia(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 1200.0),
                lectura_energia(datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc), 1500.0),
                lectura_energia(datetime(2026, 3, 4, 23, 0, tzinfo=timezone.utc), 1700.0),
            ]
        }
    )
    # EnB solo base temporal (sec=0, potencia_base=10 kW, 96h -> 960 kWh total -> ~240 kWh/día, nunca 960/2=480)
    uc_base = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(sec_referencia=0.0, potencia_base_kw=10.0),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(),
        produccion=_automate([]),
    )
    res_base = uc_base.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta, horas_periodo=96.0)
    assert len(res_base.puntos_cusum) == 2
    assert res_base.puntos_cusum[0].energia_esperada_kwh == pytest.approx(240.0, abs=0.5)

    # EnB con SEC > 0 y producción total manual (sin producción diaria) -> calcula total pero omite CUSUM diaria
    uc_sec = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(sec_referencia=2.0, potencia_base_kw=5.0),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(),
        produccion=_automate([]),
    )
    res_sec = uc_sec.ejecutar(
        planta_id="planta-1", desde=desde, hasta=hasta, unidades_producidas=300.0, horas_periodo=96.0
    )
    assert res_sec.ahorro_total_kwh is not None
    assert res_sec.puntos_cusum == []


def test_punto_4_energia_reinicio_contador_fin_menor_inicio_es_hueco_no_cero():
    desde = datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 3, 1, 23, 59, tzinfo=timezone.utc)
    telemetria = FakeTelemetriaRepo(
        {
            "dev-frontera": [
                lectura_energia(datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc), 5000.0),
                lectura_energia(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc), 200.0),
            ]
        }
    )
    uc = ConsultarAhorrosCusumUseCase(
        repo_organizaciones=FakeOrgRepo(),
        repo_telemetria=telemetria,
        repo_dispositivos=FakeDispositivosRepo(),
        produccion=_automate([]),
    )
    res = uc.ejecutar(planta_id="planta-1", desde=desde, hasta=hasta)
    assert res.enpi_tipo == "sin_datos"
    assert res.enpi_valor is None
    assert res.ahorro_total_kwh is None
    assert res.es_mejora is None
    assert res.puntos_cusum == []
    assert any("contador reiniciado o reemplazado" in h.lower() for h in res.huecos)


def test_costo_estimado_incluye_distribuidora_y_tarifa():
    class _FakeConsultarTelemetria:
        def listar_energia_agregada(self, dispositivo_id: str, granularidad: str, zona: str, dias: int):
            return []

    uc = ConsultarCostoEstimadoUseCase(
        repo_organizaciones=FakeOrgRepo(),
        repo_telemetria=FakeTelemetriaRepo({}),
        consultar_telemetria=_FakeConsultarTelemetria(),  # type: ignore[arg-type]
    )
    res = uc.ejecutar(planta_id="planta-1")
    assert res.distribuidora == "EDENOR"
    assert res.tarifa == "T3-MT"
    assert "EDENOR" in (res.detalle_tarifa or "")
    assert "T3-MT" in (res.detalle_tarifa or "")
