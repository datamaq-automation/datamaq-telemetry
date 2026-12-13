# tests/unit/test_reportar_consumo_periodo.py
from datetime import datetime, timezone
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from src.application.dtos.fastmcp_dto import ReporteConsumoPeriodoResponseDTO
from src.application.use_cases.reportar_consumo_periodo import (
    ReportarConsumoPeriodoUseCase,
    clasificar_franja,
)
from src.domain.telemetria.entities import (
    AcumuladoEnergia,
    LecturaInstantanea,
    MedicionFase,
    NodoUnifilar,
    Planta,
)
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.value_objects import (
    EnergiaActiva,
    EnergiaReactiva,
    PotenciaActiva,
    PotenciaReactiva,
    TipoNodoUnifilar,
)
from src.infrastructure.fastapi.dependencies import (
    get_reportar_consumo_periodo_use_case,
    get_usuario_actual,
)
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.fastapi.server import create_app
from src.infrastructure.settings.config import get_settings

_ZONA_BA = ZoneInfo("America/Argentina/Buenos_Aires")


def test_clasificar_franja_reglas_oficiales():
    # Lunes (0): Valle antes de las 05:00
    lunes_valle_madrugada = datetime(2026, 10, 5, 3, 30, tzinfo=_ZONA_BA)
    assert clasificar_franja(lunes_valle_madrugada) == "valle"

    # Lunes: Resto 05:00 a 18:00
    lunes_resto_manana = datetime(2026, 10, 5, 9, 0, tzinfo=_ZONA_BA)
    assert clasificar_franja(lunes_resto_manana) == "resto"
    lunes_resto_tarde = datetime(2026, 10, 5, 17, 59, tzinfo=_ZONA_BA)
    assert clasificar_franja(lunes_resto_tarde) == "resto"

    # Lunes: Punta 18:00 a 23:00
    lunes_punta_inicio = datetime(2026, 10, 5, 18, 0, tzinfo=_ZONA_BA)
    assert clasificar_franja(lunes_punta_inicio) == "punta"
    lunes_punta_noche = datetime(2026, 10, 5, 22, 59, tzinfo=_ZONA_BA)
    assert clasificar_franja(lunes_punta_noche) == "punta"

    # Lunes: Valle a partir de las 23:00
    lunes_valle_noche = datetime(2026, 10, 5, 23, 0, tzinfo=_ZONA_BA)
    assert clasificar_franja(lunes_valle_noche) == "valle"

    # Sábado (5): No hay franja punta en fines de semana
    sabado_tarde = datetime(2026, 10, 10, 19, 0, tzinfo=_ZONA_BA)
    assert clasificar_franja(sabado_tarde) == "resto"

    # Domingo (6): Valle noche
    domingo_valle = datetime(2026, 10, 11, 23, 30, tzinfo=_ZONA_BA)
    assert clasificar_franja(domingo_valle) == "valle"


def _crear_acumulado(
    dev_id: str,
    momento: datetime,
    kwh: float,
    kvarh: float,
) -> AcumuladoEnergia:
    return AcumuladoEnergia(
        id=None,
        dispositivo_id=dev_id,
        registrado_en=momento,
        energia_activa_neta=EnergiaActiva(kwh=kwh),
        energia_reactiva_neta=EnergiaReactiva(kvarh=kvarh),
    )


def test_camino_feliz_con_franjas_acumuladores_energia():
    repo_org = MagicMock()
    repo_tel = MagicMock()

    planta = Planta(id="planta-beta", organizacion_id="org-1", nombre="BETA")
    repo_org.obtener_planta_por_id.return_value = planta

    acometida = NodoUnifilar(
        id="nodo-acometida",
        planta_id="planta-beta",
        nombre="Acometida MT",
        tipo=TipoNodoUnifilar.ACOMETIDA,
        tension_nominal_v=13200.0,
        distribuidora="edelap",
        categoria_tarifaria="T5",
        esquema_potencia="por_franja",
        potencia_contratada_punta_kw=800.0,
        potencia_contratada_fuera_punta_kw=850.0,
        device_id="dev-acometida",
    )
    repo_org.obtener_nodos_unifilar.return_value = [acometida]

    # Secuencia de lecturas: Valle (02:00 -> 03:00), Resto (10:00 -> 11:00), Punta (19:00 -> 20:00) el lunes 2026-10-05
    t0 = datetime(2026, 10, 5, 2, 0, tzinfo=_ZONA_BA).astimezone(timezone.utc)
    t1_valle = datetime(2026, 10, 5, 3, 0, tzinfo=_ZONA_BA).astimezone(timezone.utc)
    t2_resto = datetime(2026, 10, 5, 11, 0, tzinfo=_ZONA_BA).astimezone(timezone.utc)
    t3_punta = datetime(2026, 10, 5, 20, 0, tzinfo=_ZONA_BA).astimezone(timezone.utc)

    acumulados = [
        _crear_acumulado("dev-acometida", t0, 1000.0, 200.0),
        _crear_acumulado("dev-acometida", t1_valle, 1100.0, 230.0),  # +100 kWh, +30 kvarh en valle
        _crear_acumulado("dev-acometida", t2_resto, 1350.0, 310.0),  # +250 kWh, +80 kvarh en resto
        _crear_acumulado("dev-acometida", t3_punta, 1500.0, 360.0),  # +150 kWh, +50 kvarh en punta
    ]
    repo_tel.listar_energias.return_value = acumulados

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)
    res = use_case.ejecutar(
        planta_id="planta-beta",
        periodo_desde=t0,
        periodo_hasta=t3_punta,
    )

    assert isinstance(res, ReporteConsumoPeriodoResponseDTO)
    assert res.planta_id == "planta-beta"
    assert res.estado_franjas == "configuradas"
    assert res.distribuidora == "edelap"
    assert res.tarifa == "T5"
    assert res.energia_activa_total_kwh == 500.0  # 100 + 250 + 150
    assert res.energia_reactiva_total_kvarh == 160.0  # 30 + 80 + 50
    assert res.energia_valle_kwh == 100.0
    assert res.energia_resto_kwh == 250.0
    assert res.energia_punta_kwh == 150.0
    assert res.factor_potencia_medio is not None
    assert 0.94 <= res.factor_potencia_medio <= 0.96
    assert "dev-acometida" in res.dispositivos_involucrados


def test_camino_feliz_con_franjas_instantaneas():
    repo_org = MagicMock()
    repo_tel = MagicMock()

    planta = Planta(id="planta-beta", organizacion_id="org-1", nombre="BETA")
    repo_org.obtener_planta_por_id.return_value = planta

    acometida = NodoUnifilar(
        id="nodo-acometida",
        planta_id="planta-beta",
        nombre="Acometida MT",
        tipo=TipoNodoUnifilar.ACOMETIDA,
        tension_nominal_v=13200.0,
        distribuidora="edenor",
        categoria_tarifaria="T3",
        esquema_potencia="por_franja",
        device_id="dev-inst-1",
    )
    repo_org.obtener_nodos_unifilar.return_value = [acometida]

    # Sin acumuladores en telemetry_energy
    repo_tel.listar_energias.return_value = []

    # Dos lecturas instantáneas el lunes 2026-10-05 a las 18:00 y 19:00 (punta)
    t0 = datetime(2026, 10, 5, 18, 0, tzinfo=_ZONA_BA).astimezone(timezone.utc)
    t1 = datetime(2026, 10, 5, 19, 0, tzinfo=_ZONA_BA).astimezone(timezone.utc)

    l0 = LecturaInstantanea(
        id=1,
        dispositivo_id="dev-inst-1",
        registrado_en=t0,
        fase_r=MedicionFase(),
        fase_s=MedicionFase(),
        fase_t=MedicionFase(),
        potencia_activa_total=PotenciaActiva.desde_kw(100.0),
        potencia_reactiva_total=PotenciaReactiva.desde_kvar(30.0),
    )
    l1 = LecturaInstantanea(
        id=2,
        dispositivo_id="dev-inst-1",
        registrado_en=t1,
        fase_r=MedicionFase(),
        fase_s=MedicionFase(),
        fase_t=MedicionFase(),
        potencia_activa_total=PotenciaActiva.desde_kw(100.0),
        potencia_reactiva_total=PotenciaReactiva.desde_kvar(30.0),
    )
    repo_tel.listar_instantaneas.return_value = [l0, l1]

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)
    res = use_case.ejecutar(
        planta_id="planta-beta",
        periodo_desde=t0,
        periodo_hasta=t1,
    )

    assert res.estado_franjas == "configuradas"
    assert res.energia_activa_total_kwh == 100.0
    assert res.energia_reactiva_total_kvarh == 30.0
    assert res.energia_punta_kwh == 100.0
    assert res.energia_resto_kwh == 0.0
    assert res.energia_valle_kwh == 0.0


def test_planta_capacidad_unica_sin_franjas():
    repo_org = MagicMock()
    repo_tel = MagicMock()

    planta = Planta(id="planta-alfa", organizacion_id="org-2", nombre="Alfa")
    repo_org.obtener_planta_por_id.return_value = planta

    acometida = NodoUnifilar(
        id="nodo-alfa",
        planta_id="planta-alfa",
        nombre="Acometida MT",
        tipo=TipoNodoUnifilar.ACOMETIDA,
        tension_nominal_v=13200.0,
        distribuidora="edesur",
        categoria_tarifaria="T3-MT",
        esquema_potencia="capacidad_unica",
        capacidad_convenida_kw=848.4,
        device_id="dev-alfa",
    )
    repo_org.obtener_nodos_unifilar.return_value = [acometida]

    t0 = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 10, 2, 0, 0, tzinfo=timezone.utc)

    repo_tel.listar_energias.return_value = [
        _crear_acumulado("dev-alfa", t0, 5000.0, 1000.0),
        _crear_acumulado("dev-alfa", t1, 6200.0, 1300.0),
    ]

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)
    res = use_case.ejecutar(planta_id="planta-alfa", periodo_desde=t0, periodo_hasta=t1)

    assert res.estado_franjas == "franjas_no_configuradas"
    assert res.energia_activa_total_kwh == 1200.0
    assert res.energia_reactiva_total_kvarh == 300.0
    assert res.energia_punta_kwh is None
    assert res.energia_resto_kwh is None
    assert res.energia_valle_kwh is None
    assert res.factor_potencia_medio is not None


def test_periodo_sin_lecturas():
    repo_org = MagicMock()
    repo_tel = MagicMock()

    planta = Planta(id="planta-vacia", organizacion_id="org-1", nombre="Vacía")
    repo_org.obtener_planta_por_id.return_value = planta
    acometida = NodoUnifilar(
        id="nodo-vacia",
        planta_id="planta-vacia",
        nombre="Acometida",
        tipo=TipoNodoUnifilar.ACOMETIDA,
        tension_nominal_v=380.0,
        distribuidora="edesur",
        categoria_tarifaria="T3",
        esquema_potencia="por_franja",
        device_id="dev-vacio",
    )
    repo_org.obtener_nodos_unifilar.return_value = [acometida]
    repo_tel.listar_energias.return_value = []
    repo_tel.listar_instantaneas.return_value = []

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)
    res = use_case.ejecutar(planta_id="planta-vacia")

    assert res.energia_activa_total_kwh == 0.0
    assert res.energia_reactiva_total_kvarh == 0.0
    assert res.factor_potencia_medio is None
    assert "No se registraron lecturas de telemetría" in res.descargo_tecnico


def test_planta_inexistente_lanza_error_controlado():
    repo_org = MagicMock()
    repo_tel = MagicMock()
    repo_org.obtener_planta_por_id.return_value = None

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)
    with pytest.raises(PlantaNoEncontradaError, match="Planta inexistente no encontrada"):
        use_case.ejecutar(planta_id="inexistente")


def test_endpoint_http_consumo_periodo_200_y_404():
    app = create_app(get_settings())

    mock_use_case = MagicMock()
    mock_use_case.ejecutar.return_value = ReporteConsumoPeriodoResponseDTO(
        planta_id="planta-test",
        periodo_desde=datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc),
        periodo_hasta=datetime(2026, 10, 15, 0, 0, tzinfo=timezone.utc),
        energia_activa_total_kwh=1000.0,
        energia_reactiva_total_kvarh=300.0,
        energia_punta_kwh=300.0,
        energia_resto_kwh=500.0,
        energia_valle_kwh=200.0,
        factor_potencia_medio=0.96,
        estado_franjas="configuradas",
        distribuidora="edelap",
        tarifa="T5",
        dispositivos_involucrados=["dev-1"],
        descargo_tecnico="Cálculo conforme a cuadro tarifario.",
    )

    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "user-1", "org_id": "org-1"}
    app.dependency_overrides[resolver_planta_permitida] = lambda planta_id=None: planta_id
    app.dependency_overrides[get_reportar_consumo_periodo_use_case] = lambda: mock_use_case

    client = TestClient(app)

    # 200 OK
    resp_ok = client.get("/api/v1/analitica/consumo-periodo/planta-test?dias=14")
    assert resp_ok.status_code == 200
    data = resp_ok.json()
    assert data["planta_id"] == "planta-test"
    assert data["estado_franjas"] == "configuradas"
    assert data["energia_punta_kwh"] == 300.0

    # 404 NOT FOUND
    mock_use_case.ejecutar.side_effect = PlantaNoEncontradaError("Planta no encontrada.")
    resp_404 = client.get("/api/v1/analitica/consumo-periodo/planta-no-existe")
    assert resp_404.status_code == 404
    assert "no encontrada" in resp_404.json()["detail"].lower()


def test_planta_sin_acometida():
    repo_org = MagicMock()
    repo_tel = MagicMock()

    planta = Planta(id="planta-sin-acometida", organizacion_id="org-1", nombre="Sin Acometida")
    repo_org.obtener_planta_por_id.return_value = planta
    repo_org.obtener_nodos_unifilar.return_value = []

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)
    res = use_case.ejecutar(planta_id="planta-sin-acometida")

    assert res.estado_franjas == "franjas_no_configuradas"
    assert res.dispositivos_involucrados == []
    assert res.energia_activa_total_kwh == 0.0
    assert "No se registraron lecturas" in res.descargo_tecnico


def test_planta_tarifa_t1_o_t2_sin_franjas():
    repo_org = MagicMock()
    repo_tel = MagicMock()

    planta = Planta(id="planta-t1", organizacion_id="org-1", nombre="Comercio T1")
    repo_org.obtener_planta_por_id.return_value = planta
    acometida = NodoUnifilar(
        id="nodo-acometida",
        planta_id="planta-t1",
        nombre="Acometida T1",
        tipo=TipoNodoUnifilar.ACOMETIDA,
        tension_nominal_v=220.0,
        distribuidora="edenor",
        categoria_tarifaria="T1-G",
        device_id="dev-t1",
    )
    repo_org.obtener_nodos_unifilar.return_value = [acometida]
    repo_tel.listar_energias.return_value = []
    repo_tel.listar_instantaneas.return_value = []

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)
    res = use_case.ejecutar(planta_id="planta-t1")

    assert res.estado_franjas == "franjas_no_configuradas"
    assert res.tarifa == "T1-G"


def test_fallback_facturas_distribuidora():
    repo_org = MagicMock()
    repo_tel = MagicMock()

    planta = Planta(id="planta-facturas", organizacion_id="org-1", nombre="Con Facturas")
    repo_org.obtener_planta_por_id.return_value = planta
    acometida = NodoUnifilar(
        id="nodo-acometida",
        planta_id="planta-facturas",
        nombre="Acometida MT",
        tipo=TipoNodoUnifilar.ACOMETIDA,
        tension_nominal_v=13200.0,
        distribuidora=None,
        categoria_tarifaria=None,
        esquema_potencia="por_franja",
        device_id="dev-fac",
    )
    repo_org.obtener_nodos_unifilar.return_value = [acometida]

    factura_mock = MagicMock()
    factura_mock.distribuidora = "edelap"
    factura_mock.categoria_tarifaria = "T5"
    repo_org.obtener_facturas_planta.return_value = [factura_mock]

    repo_tel.listar_energias.return_value = []
    repo_tel.listar_instantaneas.return_value = []

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)
    res = use_case.ejecutar(planta_id="planta-facturas")

    assert res.distribuidora == "edelap"
    assert res.tarifa == "T5"
    assert res.estado_franjas == "configuradas"


def test_fechas_invertidas_y_omision_fechas():
    repo_org = MagicMock()
    repo_tel = MagicMock()

    planta = Planta(id="planta-fechas", organizacion_id="org-1", nombre="Fechas")
    repo_org.obtener_planta_por_id.return_value = planta
    repo_org.obtener_nodos_unifilar.return_value = []

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)

    # Fechas invertidas se reordenan automáticamente
    t_pasado = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    t_futuro = datetime(2026, 10, 10, 0, 0, tzinfo=timezone.utc)
    res_inv = use_case.ejecutar(planta_id="planta-fechas", periodo_desde=t_futuro, periodo_hasta=t_pasado)
    assert res_inv.periodo_desde == t_pasado
    assert res_inv.periodo_hasta == t_futuro

    # Omisión de fechas usa dias (default 30)
    res_default = use_case.ejecutar(planta_id="planta-fechas", dias=10)
    delta = res_default.periodo_hasta - res_default.periodo_desde
    assert delta.days == 10


def test_lectura_instantanea_por_fases_y_lectura_unica():
    repo_org = MagicMock()
    repo_tel = MagicMock()

    planta = Planta(id="planta-fases", organizacion_id="org-1", nombre="Fases")
    repo_org.obtener_planta_por_id.return_value = planta
    acometida = NodoUnifilar(
        id="nodo-acometida",
        planta_id="planta-fases",
        nombre="Acometida MT",
        tipo=TipoNodoUnifilar.ACOMETIDA,
        tension_nominal_v=13200.0,
        distribuidora="edenor",
        categoria_tarifaria="T3",
        esquema_potencia="por_franja",
        device_id="dev-fases",
    )
    repo_org.obtener_nodos_unifilar.return_value = [acometida]
    repo_tel.listar_energias.return_value = []

    # Una sola lectura con potencia en fases (potencia_activa_total = None) el lunes a las 20:00 (punta)
    t_punta = datetime(2026, 10, 5, 20, 0, tzinfo=_ZONA_BA).astimezone(timezone.utc)
    lectura_fases = LecturaInstantanea(
        id=1,
        dispositivo_id="dev-fases",
        registrado_en=t_punta,
        fase_r=MedicionFase(
            potencia_activa=PotenciaActiva.desde_kw(20.0), potencia_reactiva=PotenciaReactiva.desde_kvar(5.0)
        ),
        fase_s=MedicionFase(
            potencia_activa=PotenciaActiva.desde_kw(20.0), potencia_reactiva=PotenciaReactiva.desde_kvar(5.0)
        ),
        fase_t=MedicionFase(
            potencia_activa=PotenciaActiva.desde_kw(20.0), potencia_reactiva=PotenciaReactiva.desde_kvar(5.0)
        ),
        potencia_activa_total=None,
        potencia_reactiva_total=None,
    )
    repo_tel.listar_instantaneas.return_value = [lectura_fases]

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)
    res = use_case.ejecutar(planta_id="planta-fases", periodo_desde=t_punta, periodo_hasta=t_punta)

    assert res.energia_activa_total_kwh == 60.0  # 60 kW * 1 h
    assert res.energia_reactiva_total_kvarh == 15.0
    assert res.energia_punta_kwh == 60.0


def test_acumuladores_con_reset_o_delta_negativo():
    repo_org = MagicMock()
    repo_tel = MagicMock()

    planta = Planta(id="planta-reset", organizacion_id="org-1", nombre="Reset")
    repo_org.obtener_planta_por_id.return_value = planta
    acometida = NodoUnifilar(
        id="nodo-acometida",
        planta_id="planta-reset",
        nombre="Acometida",
        tipo=TipoNodoUnifilar.ACOMETIDA,
        tension_nominal_v=380.0,
        distribuidora="edesur",
        categoria_tarifaria="T3",
        esquema_potencia="por_franja",
        device_id="dev-reset",
    )
    repo_org.obtener_nodos_unifilar.return_value = [acometida]

    t0 = datetime(2026, 10, 5, 10, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 10, 5, 11, 0, tzinfo=timezone.utc)

    # Rollover/reset del contador: el segundo acumulador es menor que el primero
    repo_tel.listar_energias.return_value = [
        _crear_acumulado("dev-reset", t0, 5000.0, 1000.0),
        _crear_acumulado("dev-reset", t1, 100.0, 50.0),
    ]

    use_case = ReportarConsumoPeriodoUseCase(repo_org, repo_tel)
    res = use_case.ejecutar(planta_id="planta-reset", periodo_desde=t0, periodo_hasta=t1)

    # El salto negativo se descarta defensivamente
    assert res.energia_activa_total_kwh == 0.0
