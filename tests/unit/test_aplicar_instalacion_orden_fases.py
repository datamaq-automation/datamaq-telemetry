"""tests/unit/test_aplicar_instalacion_orden_fases.py — #87: `orden_fases` e `invertido` declarados en el YAML llegan al Dispositivo.

Antes, `DatosMaestrosMedidorService.aplicar_instalacion` copiaba tag, tipo, TI, corrección angular y corriente nominal,
pero no `invertido` ni `orden_fases`: el YAML los declaraba y la ingesta nunca los recibía.
"""

from src.domain.telemetria.entities import Dispositivo, InstalacionMedidor
from src.domain.telemetria.servicios.datos_maestros_medidor import DatosMaestrosMedidorService
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress


def _dispositivo(**campos) -> Dispositivo:
    base = {
        "id": "d-1",
        "device_uid": MacAddress("EC:C9:FF:B5:7F:20"),
        "nombre": "Powermeter-7F20",
        "planta_id": None,
        "estado": EstadoDispositivo.ONLINE,
    }
    base.update(campos)
    return Dispositivo(**base)


def test_orden_fases_declarado_en_yaml_llega_al_dispositivo():
    instalacion = InstalacionMedidor(dispositivo_id="d-1", orden_fases=["S", "R", "T"])

    resultado = DatosMaestrosMedidorService.aplicar_instalacion(_dispositivo(), instalacion)

    assert resultado.orden_fases == ["S", "R", "T"]


def test_invertido_declarado_en_yaml_llega_al_dispositivo():
    instalacion = InstalacionMedidor(dispositivo_id="d-1", invertido=True)

    resultado = DatosMaestrosMedidorService.aplicar_instalacion(_dispositivo(), instalacion)

    assert resultado.invertido is True


def test_invertido_false_declarado_pisa_el_valor_de_la_base():
    """Un `false` explícito en el YAML es un dato declarado: no se confunde con «no declarado»."""
    instalacion = InstalacionMedidor(dispositivo_id="d-1", invertido=False)

    resultado = DatosMaestrosMedidorService.aplicar_instalacion(_dispositivo(invertido=True), instalacion)

    assert resultado.invertido is False


def test_campos_no_declarados_conservan_el_valor_de_la_base():
    """Lo que el YAML no declara sale de la base (precedencia documentada en el servicio)."""
    base = _dispositivo(invertido=True, orden_fases=["R", "S", "T"])
    instalacion = InstalacionMedidor(dispositivo_id="d-1", tag_ubicacion="TGBT")

    resultado = DatosMaestrosMedidorService.aplicar_instalacion(base, instalacion)

    assert resultado.invertido is True
    assert resultado.orden_fases == ["R", "S", "T"]


def test_sin_instalacion_el_dispositivo_no_cambia():
    base = _dispositivo(invertido=True, orden_fases=["R", "S", "T"])

    assert DatosMaestrosMedidorService.aplicar_instalacion(base, None) is base


def test_orden_fases_se_copia_y_no_comparte_la_lista_del_yaml():
    """La instalación es inmutable pero su lista no: el dispositivo no debe alias la del YAML."""
    orden = ["S", "R", "T"]
    instalacion = InstalacionMedidor(dispositivo_id="d-1", orden_fases=orden)

    resultado = DatosMaestrosMedidorService.aplicar_instalacion(_dispositivo(), instalacion)
    assert resultado.orden_fases is not None
    resultado.orden_fases.append("X")

    assert orden == ["S", "R", "T"]
    assert instalacion.orden_fases == ["S", "R", "T"]
