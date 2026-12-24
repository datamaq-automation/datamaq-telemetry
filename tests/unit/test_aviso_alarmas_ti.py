"""tests/unit/test_aviso_alarmas_ti.py — Correo interno de alarmas de TI, uno por equipo (#327)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.telemetria.servicios.episodios_ti import TIPOS_DE_TI
from src.domain.telemetria.value_objects import ResultadoEnvioCorreo
from src.infrastructure.auth.email_service import SmtpEmailService
from src.infrastructure.fastapi import vigilancia_conectividad
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.sqlalchemy.models import (
    AuditLogModel,
    DeviceAlertModel,
    DeviceModel,
    FacilityModel,
    OrganizationModel,
)
from src.infrastructure.sqlalchemy.repositories.auditoria_repository import MySQLAuditoriaRepository
from tests.helpers.esquema import crear_esquema

AHORA = datetime(2026, 12, 23, 18, 0, tzinfo=timezone.utc)  # 15:00 en Argentina
INVERTIDO, CRUCE = "TI_INVERTIDO", "CRUCE_TI_FASE"


class _Reloj(datetime):
    actual = AHORA

    @classmethod
    def now(cls, tz: object = None) -> datetime:  # type: ignore[override]
        return cls.actual


class Banco:
    def __init__(self, fabrica: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> None:
        self.fabrica = fabrica
        self.correos: list[tuple[list[str], str, str, str]] = []
        self.resultado = ResultadoEnvioCorreo.ENVIADO
        self.monkeypatch = monkeypatch
        self._id = 0

    def entregar(self, destinatarios: list[str], asunto: str, cuerpo: str, evento: str) -> ResultadoEnvioCorreo:
        self.correos.append((destinatarios, asunto, cuerpo, evento))
        return self.resultado

    def alarma(self, abre: float, cierra: float | None = None, tipo: str = INVERTIDO, equipo: str = "eq-1") -> None:
        """Minutos respecto de AHORA: -40 es hace 40 minutos."""
        self._id += 1
        with self.fabrica() as db:
            db.add(
                DeviceAlertModel(
                    id=self._id,
                    device_id=equipo,
                    alert_type=tipo,
                    message="detalle",
                    is_resolved=cierra is not None,
                    triggered_at=AHORA + timedelta(minutes=abre),
                    resolved_at=None if cierra is None else AHORA + timedelta(minutes=cierra),
                )
            )
            db.commit()

    def cerrar_todo(self, minuto: float) -> None:
        with self.fabrica() as db:
            for fila in db.scalars(select(DeviceAlertModel).where(DeviceAlertModel.is_resolved.is_(False))):
                fila.is_resolved, fila.resolved_at = True, AHORA + timedelta(minutes=minuto)
            db.commit()

    def vuelta(self, minuto: float = 0) -> int:
        """Cuántos correos salieron. Cada vuelta abre su sesión: equivale a reiniciar el servicio."""
        _Reloj.actual = AHORA + timedelta(minutes=minuto)
        antes = len(self.correos)
        vigilancia_conectividad.avisar_alarmas_ti_una_vez(get_settings())
        return len(self.correos) - antes


@pytest.fixture
def banco(monkeypatch: pytest.MonkeyPatch) -> Iterator[Banco]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    crear_esquema(engine)
    fabrica = sessionmaker(autoflush=False, bind=engine)
    with fabrica() as db:
        db.add(OrganizationModel(id="org", nombre="Org"))
        db.flush()
        db.add(FacilityModel(id="pl-1", organization_id="org", name="Planta\nNorte"))
        db.flush()
        for n in (1, 2):
            uid = f"AA:BB:CC:DD:EE:0{n}"
            db.add(DeviceModel(id=f"eq-{n}", facility_id="pl-1", device_uid=uid, name=f"Tablero {n}"))
        db.commit()
    creado = Banco(fabrica, monkeypatch)
    monkeypatch.setattr(vigilancia_conectividad, "get_session_factory", lambda: fabrica)
    monkeypatch.setattr(vigilancia_conectividad, "datetime", _Reloj)
    monkeypatch.setattr(SmtpEmailService, "entregar_texto", lambda _, *datos: creado.entregar(*datos))
    monkeypatch.setattr(get_settings(), "ALERTAS_TI_DESTINATARIOS", "a@datamaq.example, b@datamaq.example")
    monkeypatch.setattr(get_settings(), "FRONTEND_URL", "https://app.example/")
    monkeypatch.setattr(get_settings(), "API_SOLO_LECTURA", False)
    monkeypatch.setattr(get_settings(), "INGESTA_PERSISTENCIA_HABILITADA", True)
    yield creado
    engine.dispose()


def test_avisa_a_los_treinta_minutos_y_no_antes(banco: Banco) -> None:
    banco.alarma(0)
    assert banco.vuelta(29) == 0
    assert banco.vuelta(30) == 1


def test_texto_del_correo(banco: Banco) -> None:
    banco.alarma(-60, -50)
    banco.alarma(-40)
    banco.alarma(-20, -10, tipo=CRUCE)
    banco.vuelta()
    assert banco.correos == [
        (
            ["a@datamaq.example", "b@datamaq.example"],
            "Alarmas de TI — Tablero 1 (Planta Norte)",
            "Equipo: Tablero 1 (AABBCCDDEE01)\nPlanta: Planta Norte\n\n"
            "- TI invertido: desde las 14:00 del 23/12. Se abrió 2 veces. Sigue abierta.\n"
            "- Cruce de TI y fase: desde las 14:40 del 23/12. Se abrió 1 vez. "
            "Se cerró a las 14:50 del 23/12, puede volver.\n\n"
            "Verlo: https://app.example/plantas/pl-1/dispositivos/eq-1\n\nAviso interno de DataMaq.\n",
            "email_alarmas_ti",
        )
    ]


def test_los_rebotes_suman_treinta_minutos(banco: Banco) -> None:
    banco.alarma(-32, -30)
    banco.alarma(-15, -14)
    assert banco.vuelta(-10) == 0
    banco.alarma(-3)
    assert banco.vuelta() == 1
    assert "Se abrió 3 veces" in banco.correos[0][2]


@pytest.mark.parametrize(("cierre", "correos"), [(-39, 1), (-40, 0), (-41, 0)])
def test_un_cierre_de_treinta_minutos_o_mas_corta_el_episodio(banco: Banco, cierre: float, correos: int) -> None:
    banco.alarma(-60, cierre)
    banco.alarma(-10)
    assert banco.vuelta() == correos


def test_con_dos_fases_el_episodio_sigue_mientras_quede_una_abierta(banco: Banco) -> None:
    banco.alarma(-90)
    banco.alarma(-80, -70)
    assert banco.vuelta() == 1
    assert "Sigue abierta" in banco.correos[0][2]


def test_dos_tipos_en_un_equipo_son_un_solo_correo(banco: Banco) -> None:
    banco.alarma(-30)
    banco.alarma(-10, tipo=CRUCE)
    assert banco.vuelta() == 1
    assert banco.vuelta(30) == 0


def test_dos_equipos_son_dos_correos(banco: Banco) -> None:
    banco.alarma(-30)
    banco.alarma(-30, equipo="eq-2")
    assert banco.vuelta() == 2


def test_un_tipo_nuevo_avisa_dentro_de_las_veinticuatro_horas(banco: Banco) -> None:
    banco.alarma(-30)
    assert banco.vuelta() == 1
    banco.alarma(60, tipo=CRUCE)
    assert banco.vuelta(89) == 0
    assert banco.vuelta(90) == 1


def test_otro_episodio_del_mismo_tipo_espera_las_veinticuatro_horas(banco: Banco) -> None:
    banco.alarma(-30)
    assert banco.vuelta() == 1
    banco.cerrar_todo(10)
    banco.alarma(120)
    assert banco.vuelta(24 * 60 - 1) == 0
    assert banco.vuelta(24 * 60) == 1


def test_un_episodio_ya_avisado_no_se_repite_aunque_dure_dias(banco: Banco) -> None:
    banco.alarma(-30)
    assert banco.vuelta() == 1
    assert [banco.vuelta(dias * 24 * 60) for dias in (1, 2, 5)] == [0, 0, 0]


def test_al_encenderla_no_avisa_episodios_cerrados(banco: Banco) -> None:
    banco.alarma(-300, -100)
    banco.alarma(-90, -30, tipo=CRUCE)
    assert banco.vuelta() == 0


def test_un_equipo_desactivado_no_avisa(banco: Banco) -> None:
    banco.alarma(-60)
    with banco.fabrica() as db:
        db.get_one(DeviceModel, "eq-1").esta_activo = False
        db.commit()
    assert banco.vuelta() == 0


def test_otras_alarmas_no_cuentan(banco: Banco) -> None:
    banco.alarma(-60, tipo="BAJA_TENSION")
    assert banco.vuelta() == 0


@pytest.mark.parametrize("tipo", TIPOS_DE_TI)
def test_avisa_por_cada_tipo(banco: Banco, tipo: str) -> None:
    banco.alarma(-30, tipo=tipo)
    assert banco.vuelta() == 1


@pytest.mark.parametrize(
    ("resultado", "intentos"), [(ResultadoEnvioCorreo.SIN_SERVIDOR, 1), (ResultadoEnvioCorreo.FALLIDO, 2)]
)
def test_lo_que_no_sale_se_reintenta(banco: Banco, resultado: ResultadoEnvioCorreo, intentos: int) -> None:
    banco.alarma(-30)
    banco.alarma(-30, equipo="eq-2")
    banco.resultado = resultado
    assert (banco.vuelta(), banco.vuelta(1)) == (intentos, intentos)
    banco.resultado = ResultadoEnvioCorreo.ENVIADO
    assert (banco.vuelta(2), banco.vuelta(3)) == (2, 0)


@pytest.mark.parametrize(
    ("campo", "valor"),
    [("ALERTAS_TI_DESTINATARIOS", " , "), ("API_SOLO_LECTURA", True), ("INGESTA_PERSISTENCIA_HABILITADA", False)],
)
def test_apagado_no_manda_ni_anota(banco: Banco, campo: str, valor: object) -> None:
    banco.monkeypatch.setattr(get_settings(), campo, valor)
    banco.alarma(-60)
    assert banco.vuelta() == 0
    with banco.fabrica() as db:
        assert db.scalar(select(func.count()).select_from(AuditLogModel)) == 0


def test_el_envio_queda_en_la_auditoria_sin_romper_la_cadena(banco: Banco) -> None:
    banco.alarma(-30)
    banco.vuelta()
    with banco.fabrica() as db:
        fila = db.scalars(select(AuditLogModel)).one()
        assert (fila.recurso_id, fila.metadatos) == ("eq-1", {"tipos": [INVERTIDO]})
        assert MySQLAuditoriaRepository(db).verificar_integridad().valido


def test_por_defecto_esta_apagado() -> None:
    assert Settings.model_fields["ALERTAS_TI_DESTINATARIOS"].default == ""


def test_un_error_del_aviso_no_corta_el_monitor(monkeypatch: pytest.MonkeyPatch) -> None:
    vueltas: list[str] = []

    async def dormir(_: float) -> None:
        if len(vueltas) == 2:
            raise asyncio.CancelledError

    def falla(_: Settings) -> None:
        raise RuntimeError

    monkeypatch.setattr(vigilancia_conectividad.asyncio, "sleep", dormir)
    monkeypatch.setattr(vigilancia_conectividad, "vigilar_conectividad_una_vez", lambda _: vueltas.append("ok"))
    monkeypatch.setattr(vigilancia_conectividad, "avisar_alarmas_ti_una_vez", falla)
    asyncio.run(vigilancia_conectividad.loop_vigilancia_conectividad())
    assert vueltas == ["ok", "ok"]
