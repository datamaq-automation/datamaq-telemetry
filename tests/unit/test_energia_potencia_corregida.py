"""tests/unit/test_energia_potencia_corregida.py — #93: energía derivada de la potencia corregida, opt-in por dispositivo.

La derivación se activa SOLO para dispositivos que lo declaran explícitamente en `data/organizaciones.yml`
(`energia_desde_potencia_corregida: true`). La corrección angular no basta: el Trafo 1 (364) tiene corrección no nula
y su energía debe seguir saliendo del contador, que es el correcto (evidencia en datamaq#91).

Con el flag, la energía de las filas nuevas se integra de la potencia corregida (trapecio entre muestras), anclada a la
última fila guardada. Sin el flag, sigue saliendo el contador, sin cambios.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

from src.application.services.energia_potencia_corregida import (
    TOPE_HUECO_S,
    IntegradorEnergiaPotenciaCorregida,
    configurar_integrador_compartido,
)
from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.domain.telemetria.entities import AcumuladoEnergia, Dispositivo
from src.domain.telemetria.value_objects import EnergiaActiva, EstadoDispositivo, MacAddress

T0 = datetime(2026, 11, 14, 12, 0, 0, tzinfo=timezone.utc)
EPOCH_T0 = int(T0.timestamp())
MAC = "D48C49005301"
DISPOSITIVO_ID = "dev-trafo2"
PASO_MUESTRA_S = 60


# --- Integrador: continuidad, ancla y hueco -----------------------------------------


def test_sin_ancla_no_hay_energia_derivada():
    integrador = IntegradorEnergiaPotenciaCorregida(ancla=lambda _id: None)

    integrador.registrar_potencia("dev", T0, 1000.0)

    assert integrador.energia_kwh("dev") is None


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
    integrador.registrar_potencia("dev", T0 + timedelta(seconds=301), 3600.0)

    # 3600 W durante 301 s = 0,301 kWh: el jitter de 1 s sobre el período de 5 minutos no es un hueco (#599)
    assert abs(integrador.energia_kwh("dev") - 100.301) < 1e-9


# --- Opt-in por dispositivo ----------------------------------------------------------


def test_registrar_si_opt_in_ignora_dispositivo_sin_flag():
    integrador = IntegradorEnergiaPotenciaCorregida(ancla=lambda _id: 100.0, dispositivos_opt_in=frozenset())
    dispositivo = _dispositivo("R:-60,S:0")

    integrador.registrar_si_opt_in(dispositivo, T0, 1000.0)

    assert integrador.energia_kwh(dispositivo.id) is None


def test_registrar_si_opt_in_integra_dispositivo_con_flag():
    integrador = IntegradorEnergiaPotenciaCorregida(
        ancla=lambda _id: 100.0, dispositivos_opt_in=frozenset({DISPOSITIVO_ID})
    )
    dispositivo = _dispositivo("R:-60,S:0")

    integrador.registrar_si_opt_in(dispositivo, T0, 1000.0)
    integrador.registrar_si_opt_in(dispositivo, T0 + timedelta(seconds=PASO_MUESTRA_S), 1000.0)

    assert integrador.energia_kwh(dispositivo.id) is not None


def test_aplicar_sin_flag_devuelve_el_acumulado_del_contador():
    integrador = IntegradorEnergiaPotenciaCorregida(ancla=lambda _id: 100.0, dispositivos_opt_in=frozenset())
    dispositivo = _dispositivo("R:-60,S:0")
    acumulado = _acumulado(80.0)

    assert integrador.aplicar(dispositivo, acumulado) is acumulado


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

    def actualizar_heartbeat(self, *args: Any, **kwargs: Any) -> None:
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

    def guardar_instantanea(self, lectura: Any) -> None:
        self.instantaneas.append(lectura)

    def guardar_energia(self, acumulado: AcumuladoEnergia, prioritario: bool = True) -> None:
        self.energias.append(acumulado)

    def guardar_alerta(self, alerta: Any) -> None:
        pass

    def listar_alertas(self, dispositivo_id: Any = None, solo_abiertas: bool = False, **kwargs: Any) -> list:
        return []


def _dispositivo(correccion: str) -> Dispositivo:
    return Dispositivo(
        id=DISPOSITIVO_ID,
        device_uid=MacAddress(MAC),
        nombre="Powermeter-7F20",
        tipo_instalacion="CONSUMO",
        fases_con_ti="R",
        estado=EstadoDispositivo.ONLINE,
        correccion_angular_fases=correccion,
    )


def _acumulado(kwh: float) -> AcumuladoEnergia:
    return AcumuladoEnergia(
        id=None,
        dispositivo_id=DISPOSITIVO_ID,
        registrado_en=T0,
        energia_activa_neta=EnergiaActiva(kwh=kwh),
    )


def _ingestar_planta_parada(correccion: str, contador_kwh: float, con_flag: bool) -> float:
    """Planta parada, contador del medidor en `contador_kwh`; devuelve la energía que se guarda.

    La ancla (última fila guardada) es 100 kWh. Con P=0, la energía derivada se queda en 100.
    """
    IngestarTelemetriaUseCase.limpiar_estado()
    opt_in = frozenset({DISPOSITIVO_ID}) if con_flag else frozenset()
    configurar_integrador_compartido(lambda _id: 100.0, opt_in)
    repo_telem = _RepoTelem(ultima_energia_kwh=100.0)
    use_case = IngestarTelemetriaUseCase(_RepoDisp(_dispositivo(correccion)), repo_telem)

    # Instantáneas cada 60 s durante 30 min, sin corriente (planta parada).
    for segundos in range(0, 1801, PASO_MUESTRA_S):
        inst = {"t": EPOCH_T0 + segundos, "n": "R", "v": 227.7, "i": 0.0, "p": 0, "q": 0}
        use_case.ejecutar(f"m/wifi/{MAC}/inst", inst)
    acc = {"t": EPOCH_T0 + 1800, "f": [{"n": "R", "a": contador_kwh}]}
    use_case.ejecutar(f"m/wifi/{MAC}/acc", acc)

    assert len(repo_telem.energias) == 1
    return repo_telem.energias[0].energia_activa_neta.kwh


def test_con_correccion_pero_sin_flag_guarda_el_contador_trafo1():
    """Trafo 1 (364): corrección no nula, sin opt-in. Su energía sigue saliendo del contador."""
    guardada = _ingestar_planta_parada(correccion="R:-60,S:60", contador_kwh=80.0, con_flag=False)

    assert abs(guardada - 80.0) < 1e-9


def test_con_correccion_y_flag_deriva_la_energia_de_la_potencia_corregida():
    """Trafo 2 (369): corrección no nula y opt-in. Con planta parada la energía queda en el ancla (100), no en 80."""
    guardada = _ingestar_planta_parada(correccion="R:-60,S:0", contador_kwh=80.0, con_flag=True)

    assert abs(guardada - 100.0) < 1e-9


def test_sin_correccion_y_sin_flag_guarda_el_contador():
    guardada = _ingestar_planta_parada(correccion="", contador_kwh=80.0, con_flag=False)

    assert abs(guardada - 80.0) < 1e-9


# --- Lector del opt-in desde el YAML -------------------------------------------------


def test_lector_yaml_solo_activa_el_flag_booleano_true(monkeypatch):
    from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository

    datos = [
        {
            "plantas": [
                {
                    "medidores": [
                        {"dispositivo_id": "trafo2", "energia_desde_potencia_corregida": True},
                        {"dispositivo_id": "trafo1", "energia_desde_potencia_corregida": False},
                        {"dispositivo_id": "texto", "energia_desde_potencia_corregida": "true"},
                        {"dispositivo_id": "viejo"},
                    ]
                }
            ]
        }
    ]
    repo = YamlOrganizacionesRepository()
    monkeypatch.setattr(repo, "_cargar_organizaciones_raw", lambda: datos)

    assert repo.dispositivos_con_energia_desde_potencia_corregida() == frozenset({"trafo2"})
