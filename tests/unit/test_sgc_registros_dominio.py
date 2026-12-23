"""tests/unit/test_sgc_registros_dominio.py — Reglas de los registros FR-15 y FR-17 (#260)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

import pytest

from src.domain.sgc.exceptions import (
    DatosRegistroInvalidosError,
    RegistroCerradoError,
    RegistroIncompletoError,
    RegistroNoReemplazableError,
)
from src.domain.sgc.plantillas_registros import (
    FR_15_V04,
    FR_17_V07,
    Exigencia,
    PlantillaRegistro,
    TipoRegistroSgc,
    plantilla_de_version,
)
from src.domain.sgc.registros import EstadoRegistroSgc, RegistroSgc
from src.domain.sgc.validacion_registros import (
    conteo_en_tolerancia,
    problemas_para_liberar,
    recepcion_pendiente,
    validar_datos,
)
from tests.helpers.registros_sgc import datos_fr15, datos_fr17

AHORA = datetime(2026, 12, 22, 18, 0, 0, 123456, tzinfo=timezone.utc)
CASOS = [(FR_15_V04, datos_fr15), (FR_17_V07, datos_fr17)]


def _registro(tipo: TipoRegistroSgc = TipoRegistroSgc.FR_15, datos: dict[str, Any] | None = None) -> RegistroSgc:
    return RegistroSgc.crear(
        registro_id="reg-1",
        tipo=tipo,
        planta_id="planta-1",
        dispositivo_id="disp-1",
        datos=datos or {},
        actor="dueño",
        ahora=AHORA,
    )


def _campos_con_problema(plantilla: PlantillaRegistro, datos: dict[str, Any]) -> set[str]:
    return {p.campo for p in problemas_para_liberar(plantilla, datos)}


@pytest.mark.parametrize(("plantilla", "datos"), CASOS)
def test_datos_completos_son_validos_y_liberables(plantilla: PlantillaRegistro, datos: Any) -> None:
    assert validar_datos(plantilla, datos()) == []
    assert problemas_para_liberar(plantilla, datos()) == []
    assert len({c.clave for c in plantilla.campos}) == len(plantilla.campos)


@pytest.mark.parametrize(("plantilla", "datos"), CASOS)
def test_cada_campo_exigido_bloquea_si_falta_y_cada_control_si_no_se_cumple(
    plantilla: PlantillaRegistro, datos: Any
) -> None:
    for campo in plantilla.campos:
        if campo.exigencia is Exigencia.OPCIONAL:
            continue
        sin_campo = {k: v for k, v in datos().items() if k != campo.clave}
        assert campo.clave in _campos_con_problema(plantilla, sin_campo), campo.clave
        if campo.exigencia is Exigencia.CUMPLIDO:
            assert campo.clave in _campos_con_problema(plantilla, {**datos(), campo.clave: False}), campo.clave


@pytest.mark.parametrize(
    ("a", "b", "cumple"),
    [(500, 505, True), (500, 495, True), (500, 506, False), (500, 494, False), (1000, 1010, True), (0, 0, False)],
)
def test_tolerancia_del_conteo(a: int, b: int, cumple: bool) -> None:
    assert conteo_en_tolerancia(a, b) is cumple


@pytest.mark.parametrize(
    ("cambios", "campo"),
    [
        ({"conteo_a": 499, "conteo_b": 499}, "conteo_a"),
        ({"conteo_b": 506}, "conteo_b"),
        ({"reinicio_b": 80}, "reinicio_b"),
        ({"conteo_fin": "2026-12-22T09:00:00-03:00"}, "conteo_fin"),
        ({"acceso_temporal": "no"}, "acceso_temporal"),
    ],
)
def test_fr15_no_se_libera_fuera_de_criterio(cambios: dict[str, Any], campo: str) -> None:
    assert _campos_con_problema(FR_15_V04, {**datos_fr15(), **cambios}) == {campo}


_TENSION_OK = {"tension_l1_smartplus": 220, "tension_l1_patron": 221, "tension_l1_exactitud": 2}


@pytest.mark.parametrize(
    ("cambios", "campos"),
    [
        ({"umbral_marcha_w": 100}, {"umbral_marcha_w"}),
        ({"p_andando_w": 100}, {"p_andando_w"}),
        ({"validacion_medicion": "no_aceptable"}, {"validacion_medicion"}),
        ({"validacion_medicion": "aceptable"}, {"validacion_medicion", "patron_instrumento"}),
        ({"validacion_medicion": "aceptable", "patron_instrumento": "Pinza", **_TENSION_OK}, set()),
        (
            {
                "validacion_medicion": "aceptable",
                "patron_instrumento": "Pinza",
                **_TENSION_OK,
                "tension_l1_exactitud": 0.5,
                "corriente_l1_smartplus": 3,
            },
            {"tension_l1", "corriente_l1"},
        ),
    ],
)
def test_fr17_umbral_y_validacion_de_la_medicion(cambios: dict[str, Any], campos: set[str]) -> None:
    assert _campos_con_problema(FR_17_V07, {**datos_fr17(), **cambios}) == campos


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("inventado", "x"),
        ("trabajo", "  "),
        ("trabajo", "x" * 1001),
        ("trabajo", "clave: hunter2"),
        ("trabajo", "mqtts://usuario:secreto@broker.example"),
        ("fecha_trabajo", "22/12/2026"),
        ("conteo_inicio", "2026-12-22T10:00:00"),
        ("conteo_inicio", 5),
        ("conteo_a", True),
        ("conteo_a", 500.5),
        ("conteo_a", -1),
        ("llega_trafico", "si"),
        ("analisis_riesgo_fr14", ["si"]),
        ("mac", "aa:bb:cc:dd:ee:01"),
        ("diagrama_sha256", "abc"),
        ("fotos_url", "http://drive.google.com/x"),
        ("fotos_url", "https://drive.google.com.example/x"),
        ("fotos_url", "https://usuario@drive.google.com/x"),
        ("fotos_url", "https://[drive.google.com/x"),
        ("fotos_url", "https://drive.google.com/"),
    ],
)
def test_datos_invalidos_se_rechazan_tambien_en_borrador(campo: str, valor: Any) -> None:
    with pytest.raises(DatosRegistroInvalidosError) as error:
        _registro(datos={campo: valor})
    assert [p.campo for p in error.value.problemas] == [campo]


@pytest.mark.parametrize("valor", [float("nan"), float("inf"), "100", True, -1])
def test_numero_invalido(valor: Any) -> None:
    assert [p.campo for p in validar_datos(FR_17_V07, {"p_detenida_w": valor})] == ["p_detenida_w"]


def test_editar_combina_borra_con_none_y_no_acepta_campos_ajenos() -> None:
    registro = _registro(datos={"trabajo": "Uno", "ntp": "x"}).editar({"trabajo": "Dos", "ntp": None}, AHORA)
    assert registro.datos == {"trabajo": "Dos"}
    with pytest.raises(DatosRegistroInvalidosError):
        registro.editar({"inventado": None}, AHORA)


def test_liberar_incompleto_informa_todo_lo_que_falta() -> None:
    with pytest.raises(RegistroIncompletoError) as error:
        _registro().liberar("dueño", AHORA)
    exigidos = {c.clave for c in FR_15_V04.campos if c.exigencia is not Exigencia.OPCIONAL}
    assert {p.campo for p in error.value.problemas} == exigidos


@pytest.mark.parametrize("cierre", ["liberar", "no_liberar"])
def test_registro_cerrado_es_inmutable_y_su_huella_detecta_cambios(cierre: str) -> None:
    borrador = _registro(datos=datos_fr15())
    cerrado = borrador.liberar("dueño", AHORA) if cierre == "liberar" else borrador.no_liberar("Falla", "dueño", AHORA)

    assert borrador.integridad_verificada is None
    assert cerrado.integridad_verificada is True
    assert replace(cerrado, datos={**cerrado.datos, "conteo_b": 500}).integridad_verificada is False
    for accion in (
        lambda: cerrado.editar({"ntp": "otro"}, AHORA),
        lambda: cerrado.liberar("dueño", AHORA),
        lambda: cerrado.no_liberar("otro", "dueño", AHORA),
    ):
        with pytest.raises(RegistroCerradoError):
            accion()


def test_reemplazo_copia_los_datos_en_un_borrador_y_solo_parte_de_un_cerrado() -> None:
    borrador = _registro(datos=datos_fr15())
    with pytest.raises(RegistroNoReemplazableError):
        borrador.crear_reemplazo(registro_id="reg-2", motivo="Error", actor="dueño", ahora=AHORA)

    nuevo = borrador.liberar("dueño", AHORA).crear_reemplazo(
        registro_id="reg-2", motivo="Error de carga", actor="dueño", ahora=AHORA
    )
    assert (nuevo.estado, nuevo.reemplaza_a_id, nuevo.sha256) == (EstadoRegistroSgc.BORRADOR, "reg-1", None)
    assert nuevo.datos == datos_fr15()


@pytest.mark.parametrize(
    ("datos", "pendiente"),
    [
        ({}, True),
        ({"recibio_nombre": "Alguien"}, True),
        ({"correo_enviado_en": "2026-12-22"}, True),
        ({"correo_respondido_en": "2026-12-23"}, False),
        ({"recibio_puesto": "Jefe", "recibio_nombre": "Alguien", "recibio_en": "2026-12-22"}, False),
    ],
)
def test_recepcion_pendiente(datos: dict[str, Any], pendiente: bool) -> None:
    assert recepcion_pendiente(datos) is pendiente


def test_version_de_plantilla_desconocida() -> None:
    with pytest.raises(ValueError, match="desconocida"):
        plantilla_de_version(TipoRegistroSgc.FR_15, "9.9")
