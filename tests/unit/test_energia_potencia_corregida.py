"""tests/unit/test_energia_potencia_corregida.py — #93: energía del Trafo 2 derivada de la potencia corregida.

El contador del medidor integra el canal R cruzado y baja con la planta parada. Con corrección angular distinta de
cero, la energía de las filas nuevas se deriva de la potencia corregida (integral trapezoidal), anclada a la última
fila guardada. Con corrección nula o ausente, la energía sigue siendo la del contador, sin cambios.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

from src.application.services.energia_potencia_corregida import (
    TOPE_HUECO_S,
    IntegradorEnergiaPotenciaCorregida,
    tiene_correccion_angular,
)
from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.domain.telemetria.entities import AcumuladoEnergia, Dispositivo, EnergiaActiva
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress

T0 = datetime(2026, 11, 14, 12, 0, 0, tzinfo=timezone.utc)
EPOCH_T0 = int(T0.timestamp())
MAC = "D48C49F03564"


# --- Helpers puros -------------------------------------------------------------------


def test_sin_correccion_cuando_el_valor_es_vacio_o_cero():
    assert tiene_correccion_angular(None) is False
    assert tiene_correccion_angular("") is False
    assert tiene_correccion_angular("R:0,S:0") is False


def test_con_correccion_distinta_de_cero_en_alguna_fase():
    assert tiene_correccion_angular("R:-60,S:0") is True
    assert tiene_correccion_angular("S:15") is True


# --- Integrador: continuidad, ancla y hueco -----------------------------------------


def test_sin_ancla_no_hay_energia_derivada():
    integrador = IntegradorEnergiaPotenciaCorregida(ancla=lambda _id: None)

    integrador.registrar_potencia("dev", T0, 1000.0)

    assert integrador.energia_kwh("dev") is None


PASO_MUESTRA_S = 60


def _muestrear(integrador: IntegradorEnergiaPotenciaCorregida, p_w: float, duracion_s: int) -> None:
    """Muestras de potencia constante cada 60 s, como las publica el medidor."""
    for segundos in range(0, duracion_s + 1, PASO_MUESTRA_S):
        integrador.registrar_potencia("dev", T0 + timedelta(seconds=segundos), p_w)


def test_planta_parada_mantiene_el_ancla_y_no_baja():
    integrador = IntegradorEnergiaPotenciaCorregida(ancla=lambda _id: 100.0)

    _muestrear(integrador, p_w=0.0, duracion_s=3600)

    assert integrador.energia_kwh("dev") == 100.0


def test_potencia_constante_integra_al_ritmo_de_la_potencia():
    integrador = IntegradorEnergiaPotenciaCorregida(ancla=lambda _id: 100.0)

    _muestrear(integrador, p_w=1000.0, duracion_s=3600)

    assert abs(integrador.energia_kwh("dev") - 101.0) < 1e-9


def test_integral_trapezoidal_entre_muestras_consecutivas():
    integrador = IntegradorEnergiaPotenciaCorregida(ancla=lambda _id: 0.0)

    integrador.registrar_potencia("dev", T0, 0.0)
    integrador.registrar_potencia("dev", T0 + timedelta(seconds=PASO_MUESTRA_S), 2000.0)

    # Trapecio: (0 + 2000) / 2 W durante 60 s = 0,0333… kWh
    esperado = (0.0 + 2000.0) / 2.0 * PASO_MUESTRA_S / 3600.0 / 1000.0
    assert abs(integrador.energia_kwh("dev") - esperado) < 1e-12


def test_hueco_de_conexion_mayor_al_tope_no_se_integra():
    integrador = IntegradorEnergiaPotenciaCorregida(ancla=lambda _id: 100.0)

    integrador.registrar_potencia("dev", T0, 5000.0)
    integrador.registrar_potencia("dev", T0 + timedelta(seconds=TOPE_HUECO_S + 1), 5000.0)

    assert integrador.energia_kwh("dev") == 100.0


def test_hueco_dentro_del_tope_si_se_integra():
    integrador = IntegradorEnergiaPotenciaCorregida(ancla=lambda _id: 100.0)

    integrador.registrar_potencia("dev", T0, 3600.0)
    integrador.registrar_potencia("dev", T0 + timedelta(seconds=TOPE_HUECO_S), 3600.0)

    # 3600 W durante 300 s = 0,3 kWh
    assert abs(integrador.energia_kwh("dev") - 100.3) < 1e-9


# --- Caso de uso de ingesta ----------------------------------------------------------


class _RepoDisp:
    def __init__(self, dispositivo: Dispositivo):
        self.dispositivos = {dispositivo.id: dispositivo}

    def obtener_por_uid(self, uid: MacAddress, medidor_id: int = 0) -> Dispositivo | None:
        return next((d for d in self.dispositivos.values() if d.device_uid.valor == uid.valor), None)

    def obtener_por_id(self, dispositivo_id: str) -> Dispositivo | None:
        return self.dispositivos.get(dispositivo_id)

    def guardar(self, dispositivo: Dispositivo) -> Dispositivo:
        self.dispositivos[dispositivo.id] = dispositivo
        return dispositivo

    def actualizar_heartbeat(self, *args, **kwargs) -> None:
        pass

    def listar(self, planta_id: str | None = None) -> list[Dispositivo]:
        return list(self.dispositivos.values())

    def contar_por_organizacion(self, organizacion_id: str) -> int:
        return len(self.dispositivos)


class _RepoTelem:
    def __init__(self, ultima_energia_kwh: float):
        self.energias: list[AcumuladoEnergia] = []
        self.instantaneas: list[Any] = []
        self._ultima_kwh = ultima_energia_kwh

    def listar_energias(self, dispositivo_id: str, limite: int, desde: datetime | None = None) -> list:
        return [
            AcumuladoEnergia(
                id=1,
                dispositivo_id=dispositivo_id,
                registrado_en=T0 - timedelta(hours=1),
                energia_activa_neta=EnergiaActiva(kwh=self._ultima_kwh),
            )
        ][:limite]

    def guardar_instantanea(self, lectura) -> None:
        self.instantaneas.append(lectura)

    def guardar_energia(self, acumulado: AcumuladoEnergia, prioritario: bool = True) -> None:
        self.energias.append(acumulado)

    def guardar_alerta(self, alerta) -> None:
        pass

    def listar_alertas(self, dispositivo_id=None, solo_abiertas=False, **kwargs) -> list:
        return []


def _dispositivo(correccion: str) -> Dispositivo:
    return Dispositivo(
        id="dev-trafo2",
        device_uid=MacAddress(MAC),
        nombre="Powermeter-7F20",
        tipo_instalacion="CONSUMO",
        fases_con_ti="R",
        estado=EstadoDispositivo.ONLINE,
        correccion_angular_fases=correccion,
    )


def _ingestar_planta_parada(correccion: str, contador_kwh: float) -> float:
    """Planta parada con el contador del medidor en `contador_kwh`; devuelve la energía que se guarda."""
    IngestarTelemetriaUseCase.limpiar_estado()
    repo_telem = _RepoTelem(ultima_energia_kwh=100.0)
    use_case = IngestarTelemetriaUseCase(_RepoDisp(_dispositivo(correccion)), repo_telem)

    # Instantáneas cada 60 s durante 30 min, sin corriente (planta parada).
    for segundos in range(0, 1801, 60):
        inst = {"t": EPOCH_T0 + segundos, "n": "R", "v": 227.7, "i": 0.0, "p": 0, "q": 0}
        use_case.ejecutar(f"m/wifi/{MAC}/inst", inst)
    acc = {"t": EPOCH_T0 + 1800, "f": [{"n": "R", "a": contador_kwh}]}
    use_case.ejecutar(f"m/wifi/{MAC}/acc", acc)

    assert len(repo_telem.energias) == 1
    return repo_telem.energias[0].energia_activa_neta.kwh


def test_dispositivo_corregido_con_planta_parada_no_baja_la_energia():
    # El contador (80 kWh) quedó por debajo del ancla (100 kWh): con corrección, rige el ancla.
    guardada = _ingestar_planta_parada(correccion="R:-60,S:0", contador_kwh=80.0)

    assert abs(guardada - 100.0) < 1e-9


def test_dispositivo_sin_correccion_guarda_el_contador_como_hasta_hoy():
    guardada = _ingestar_planta_parada(correccion="", contador_kwh=80.0)

    assert abs(guardada - 80.0) < 1e-9


def test_dispositivo_con_correccion_nula_guarda_el_contador_como_hasta_hoy():
    guardada = _ingestar_planta_parada(correccion="R:0,S:0", contador_kwh=80.0)

    assert abs(guardada - 80.0) < 1e-9
