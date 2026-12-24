"""tests/unit/test_lineas_base_mysql.py — Líneas de base energéticas en la base de datos (0-datamaq-orquestador#293)."""

from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.application.use_cases.consultar_ahorros_cusum import (
    ConsultarAhorrosCusumUseCase,
    LineaBaseNoEncontradaError,
)
from src.application.use_cases.generar_reporte_ejecutivo_sge import GenerarReporteEjecutivoIso50001UseCase
from src.application.use_cases.registrar_linea_base import RegistrarLineaBaseUseCase
from src.domain.sge.exceptions import LineaBaseEnergeticaEnConflictoError, LineaBaseEnergeticaInvalidaError
from src.domain.sge.linea_base import LineaBaseEnergetica
from src.infrastructure.sqlalchemy.models import ActivoUnifilarModel, FacilityModel, OrganizationModel
from src.infrastructure.sqlalchemy.models_sge import LineaBaseSgeModel
from src.infrastructure.sqlalchemy.repositories.lineas_base_sge_repository import MySQLLineasBaseSgeRepository
from src.infrastructure.sqlalchemy.repositories.organizaciones_telemetria_repository import (
    MySQLOrganizacionesTelemetriaRepository,
)
from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository
from tests.fakes.sge_iso50001 import lectura_energia
from tests.helpers.esquema import crear_esquema

PLANTA = "planta-1"
NODO = "nodo-1"
DATOS_SINTETICOS = Path(__file__).resolve().parents[1] / "fixtures" / "data_sintetica"


def _linea(**cambios) -> LineaBaseEnergetica:
    datos = {
        "id": "enb-1",
        "planta_id": PLANTA,
        "nodo_id": NODO,
        "nombre": "EnB 2025",
        "sec_referencia_kwh_unidad": 0.1234567,
        "potencia_base_kw": 15.0,
        "periodo_referencia_desde": date(2025, 1, 1),
        "periodo_referencia_hasta": date(2025, 12, 31),
        "congelada_en": date(2026, 1, 1),
        "autorizado_por": "admin@example.com",
        "tipo_fuente": "medicion_documentada",
        "fuente": "Planilla de mediciones de prueba",
        "unidades_producidas": 1000.0,
    }
    return LineaBaseEnergetica(**{**datos, **cambios})


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    with Session(engine) as sesion:
        sesion.add(OrganizationModel(id="org-1", nombre="Organización de prueba"))
        sesion.add(FacilityModel(id=PLANTA, organization_id="org-1", name="Planta de prueba"))
        sesion.flush()
        sesion.add(
            ActivoUnifilarModel(
                id=NODO, planta_id=PLANTA, nombre="Acometida", tipo="ACOMETIDA", orden=0, tension_nominal_v=380.0
            )
        )
        sesion.commit()
        yield sesion


# --- Reglas de la entidad (I5) ---


@pytest.mark.parametrize(
    "cambios",
    [
        {"fuente": "  "},
        {"autorizado_por": ""},
        {"tipo_fuente": "estimacion"},
        {"sec_referencia_kwh_unidad": -1.0},
        {"potencia_base_kw": float("nan")},
        {"sec_referencia_kwh_unidad": 0.0, "potencia_base_kw": 0.0},
        {"periodo_referencia_hasta": date(2025, 1, 1)},
        {"congelada_en": date(2025, 6, 1)},
        {"unidades_producidas": None},
        {"unidades_producidas": 0.0},
    ],
)
def test_rechaza_una_linea_sin_los_requisitos_minimos(cambios):
    with pytest.raises(LineaBaseEnergeticaInvalidaError):
        _linea(**cambios)


def test_sin_consumo_por_unidad_no_exige_produccion():
    assert _linea(sec_referencia_kwh_unidad=0.0, unidades_producidas=None).unidades_producidas is None


# --- Repositorio: ida y vuelta, y reemplazo sin edición ---


def test_ida_y_vuelta_sin_perdida(session):
    linea = _linea()
    repo = MySQLLineasBaseSgeRepository(session)
    repo.registrar(linea)
    session.expire_all()
    assert repo.listar_por_planta(PLANTA) == [linea]
    assert repo.listar_por_planta("otra-planta") == []


def test_un_nodo_tiene_una_sola_linea_vigente(session):
    repo = MySQLLineasBaseSgeRepository(session)
    repo.registrar(_linea())
    with pytest.raises(LineaBaseEnergeticaEnConflictoError):
        repo.registrar(_linea(id="enb-2"))
    assert [lb.id for lb in repo.listar_por_planta(PLANTA)] == ["enb-1"]


def test_reemplazar_conserva_la_anterior_sin_cambios(session):
    repo = MySQLLineasBaseSgeRepository(session)
    original = _linea()
    repo.registrar(original)
    repo.registrar(_linea(id="enb-2", potencia_base_kw=20.0, reemplaza_a_id="enb-1"))
    session.expire_all()
    nueva, anterior = repo.listar_por_planta(PLANTA)
    assert (nueva.id, nueva.vigente, nueva.reemplaza_a_id) == ("enb-2", True, "enb-1")
    assert anterior == replace(original, vigente=False)


@pytest.mark.parametrize(
    "cambios",
    [
        {"reemplaza_a_id": "no-existe"},
        {"reemplaza_a_id": "enb-1", "nodo_id": "otro-nodo"},
        {"reemplaza_a_id": "enb-1", "id": "enb-1"},
    ],
)
def test_un_reemplazo_invalido_no_toca_la_vigente(session, cambios):
    repo = MySQLLineasBaseSgeRepository(session)
    original = _linea()
    repo.registrar(original)
    with pytest.raises(LineaBaseEnergeticaEnConflictoError):
        repo.registrar(_linea(**{"id": "enb-2", **cambios}))
    session.expire_all()
    assert repo.listar_por_planta(PLANTA) == [original]


# --- Caso de uso: el nodo existe y la fuente es real ---


class TelemetriaFalsa:
    def __init__(self, *dias: date) -> None:
        self._dias = dias

    def listar_ultimos_acumulados_por_periodo(self, dispositivo_id, desde=None, granularidad="day", zona="UTC"):
        return [lectura_energia(datetime(d.year, d.month, d.day, 23, tzinfo=timezone.utc), 1.0) for d in self._dias]


def _registrar(session, linea, *dias, device_id="dev-1"):
    organizaciones = SimpleNamespace(
        obtener_nodos_unifilar=lambda _planta: [SimpleNamespace(id=NODO, device_id=device_id)]
    )
    repo = MySQLLineasBaseSgeRepository(session)
    RegistrarLineaBaseUseCase(repo, organizaciones, TelemetriaFalsa(*dias)).ejecutar(linea)
    return repo.listar_por_planta(PLANTA)


def test_con_telemetria_en_las_dos_puntas_se_registra(session):
    linea = _linea(tipo_fuente="telemetria", fuente="Energía del medidor")
    assert _registrar(session, linea, date(2025, 1, 1), date(2025, 12, 31)) == [linea]


@pytest.mark.parametrize("dias", [(), (date(2025, 1, 1),), (date(2025, 12, 31),)])
def test_sin_telemetria_en_el_periodo_se_rechaza(session, dias):
    with pytest.raises(LineaBaseEnergeticaInvalidaError, match="No hay lecturas"):
        _registrar(session, _linea(tipo_fuente="telemetria"), *dias)
    assert session.query(LineaBaseSgeModel).count() == 0


def test_un_nodo_sin_medidor_no_puede_declarar_telemetria(session):
    with pytest.raises(LineaBaseEnergeticaInvalidaError, match="no tiene medidor"):
        _registrar(session, _linea(tipo_fuente="telemetria"), device_id=None)


def test_el_nodo_tiene_que_ser_de_la_planta(session):
    with pytest.raises(LineaBaseEnergeticaInvalidaError, match="no pertenece"):
        _registrar(session, _linea(nodo_id="nodo-ajeno"))


# --- Lectura: mismo resultado que con YAML, y sin EnB no se inventa nada ---


def _yaml_y_mysql(session):
    """El YAML sintético y la misma EnB cargada en la base, con la misma planta y el mismo nodo."""
    yaml_repo = YamlOrganizacionesRepository(str(DATOS_SINTETICOS))
    planta = next(p for p in yaml_repo.listar_plantas() if yaml_repo.obtener_lineas_base_planta(p.id))
    cruda = yaml_repo.obtener_lineas_base_planta(planta.id)[0]
    session.add(FacilityModel(id=planta.id, organization_id="org-1", name=planta.nombre))
    session.flush()
    session.add(
        ActivoUnifilarModel(
            id=cruda["nodo_id"],
            planta_id=planta.id,
            nombre=cruda["nodo_nombre"],
            tipo="ACOMETIDA",
            orden=0,
            tension_nominal_v=380.0,
        )
    )
    session.commit()
    MySQLLineasBaseSgeRepository(session).registrar(
        _linea(
            id=cruda["id"],
            planta_id=planta.id,
            nodo_id=cruda["nodo_id"],
            nombre=cruda["nombre"],
            sec_referencia_kwh_unidad=cruda["sec_referencia_kwh_unidad"],
            potencia_base_kw=cruda["potencia_base_kw"],
            periodo_referencia_desde=date.fromisoformat(str(cruda["periodo_referencia_desde"])),
            periodo_referencia_hasta=date.fromisoformat(str(cruda["periodo_referencia_hasta"])),
            congelada_en=date.fromisoformat(str(cruda["congelada_en"])),
            autorizado_por=cruda["autorizado_por"],
        )
    )
    return planta.id, yaml_repo, MySQLOrganizacionesTelemetriaRepository(session)


PERIODO = {"unidades_producidas": 5000.0, "horas_periodo": 720.0, "energia_real_kwh": 11000.0}


def test_cusum_y_reporte_dan_igual_con_yaml_y_con_mysql(session):
    planta_id, yaml_repo, mysql_repo = _yaml_y_mysql(session)

    def cusum(repo):
        return ConsultarAhorrosCusumUseCase(repo).ejecutar(planta_id=planta_id, **PERIODO)

    def reporte(repo):
        planes = SimpleNamespace(listar_por_planta=lambda *_a, **_k: [])
        return GenerarReporteEjecutivoIso50001UseCase(repo, planes).ejecutar(planta_id=planta_id, **PERIODO)

    # La tarifa sale de las facturas, que no son parte de este cambio (#294).
    sin_tarifa = {"distribuidora", "tarifa", "detalle_tarifa"}
    assert cusum(mysql_repo).ahorro_total_kwh is not None
    assert cusum(mysql_repo).model_dump(exclude=sin_tarifa) == cusum(yaml_repo).model_dump(exclude=sin_tarifa)
    assert reporte(mysql_repo).lineas_base == reporte(yaml_repo).lineas_base
    assert reporte(mysql_repo).lineas_base[0].nodo_nombre


def test_sin_linea_de_base_en_la_base_no_se_lee_el_yaml(session, monkeypatch):
    monkeypatch.setattr(
        YamlOrganizacionesRepository, "obtener_lineas_base_planta", lambda *_a: pytest.fail("leyó YAML")
    )
    repo = MySQLOrganizacionesTelemetriaRepository(session)
    assert repo.obtener_lineas_base_planta(PLANTA) == []
    with pytest.raises(LineaBaseNoEncontradaError):
        ConsultarAhorrosCusumUseCase(repo).ejecutar(planta_id=PLANTA, **PERIODO)


def test_la_consulta_usa_la_vigente_y_no_la_reemplazada(session):
    repo = MySQLLineasBaseSgeRepository(session)
    repo.registrar(_linea())
    repo.registrar(_linea(id="enb-2", reemplaza_a_id="enb-1"))
    organizaciones = MySQLOrganizacionesTelemetriaRepository(session)
    assert [lb["activa"] for lb in organizaciones.obtener_lineas_base_planta(PLANTA)] == [True, False]
    assert ConsultarAhorrosCusumUseCase(organizaciones).ejecutar(planta_id=PLANTA, **PERIODO).linea_base_id == "enb-2"


def test_la_migracion_no_carga_ninguna_linea_de_base():
    archivo = next(Path(__file__).resolve().parents[2].glob("alembic/versions/*_crear_tabla_sge_lineas_base.py"))
    texto = archivo.read_text(encoding="utf-8")
    assert "op.execute" not in texto and "bulk_insert" not in texto
