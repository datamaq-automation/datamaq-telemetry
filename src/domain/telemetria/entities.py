"""src/domain/telemetria/entities.py."""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from src.domain.telemetria.value_objects import (
    CoordenadasNodoUnifilar,
    CoordenadasZona,
    Corriente,
    DiagnosticoInstalacion,
    DistribuidoraElectrica,
    EnergiaActiva,
    EnergiaReactiva,
    EsquemaPotencia,
    EstadoAvisoCorte,
    EstadoDispositivo,
    FactorPotencia,
    InterruptorCabecera,
    MacAddress,
    MetadatosPlaca,
    ModoFreeTier,
    PosicionLayout,
    PotenciaActiva,
    PotenciaAparente,
    PotenciaReactiva,
    SeveridadAlerta,
    Tension,
    TipoActivoUnifilar,
    TipoNodoUnifilar,
    VisibilidadPlan,
)


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class PlanTelemetria:
    id: str
    nombre: str
    descripcion: str
    precio_mensual_ars: Decimal
    visibilidad: VisibilidadPlan
    retencion_dias: int
    granularidad_minutos: int
    max_dispositivos: int
    canales_notificacion: list[str]
    creado_en: datetime = field(default_factory=ahora_utc)
    actualizado_en: datetime = field(default_factory=ahora_utc)


@dataclass
class Organizacion:
    """Identidad del cliente (ISA-95 nivel 4). Dato maestro: vive en `data/organizaciones.yml`.

    El estado comercial (plan, vencimiento PRO, modo free) es `Suscripcion`, no
    está acá: tiene fecha de vencimiento y se gestiona en MySQL, no por commit.
    """

    id: str
    nombre: str
    cuit: str | None = None
    email_contacto: str | None = None
    telefono_contacto: str | None = None
    es_cooperativa: bool = False
    creado_en: datetime = field(default_factory=ahora_utc)
    actualizado_en: datetime = field(default_factory=ahora_utc)


@dataclass
class Suscripcion:
    """Estado comercial de una organización (tabla `organizations` en MySQL).

    Sin fila para una organización se asume `por_defecto`: free tier privado,
    sin plan y sin PRO vigente — lo mismo que hoy da el YAML cuando no declara nada.
    """

    organizacion_id: str
    plan_id: str | None = None
    pro_vence_en: datetime | None = None
    modo_free: ModoFreeTier = ModoFreeTier.PRIVADO_BASICO
    actualizado_en: datetime = field(default_factory=ahora_utc)

    @classmethod
    def por_defecto(cls, organizacion_id: str) -> "Suscripcion":
        return cls(organizacion_id=organizacion_id)


def generar_slug_planta(nombre: str) -> str:
    """Deriva el slug legible de una planta a partir de su nombre (decisión 2026-09-25).

    Solo se usa como valor por defecto cuando el YAML no declara `slug`: una vez
    declarado, el slug queda fijo aunque la planta se renombre (no es mutable).
    """
    normalizado = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"\s+", "-", normalizado.strip().lower())
    slug = re.sub(r"[^a-z0-9-]", "", slug)
    return re.sub(r"-{2,}", "-", slug).strip("-")


@dataclass
class Planta:
    id: str
    organizacion_id: str
    nombre: str
    direccion: str | None = None
    latitud: float | None = None
    longitud: float | None = None
    layout_svg_url: str | None = None
    slug: str = ""
    zona_horaria: str | None = None  # clave IANA; None: sin declarar
    creado_en: datetime = field(default_factory=ahora_utc)
    actualizado_en: datetime = field(default_factory=ahora_utc)

    def __post_init__(self) -> None:
        if not self.slug:
            self.slug = generar_slug_planta(self.nombre)


@dataclass
class NodoUnifilar:
    id: str
    planta_id: str
    nombre: str
    tipo: TipoNodoUnifilar
    tension_nominal_v: float
    parent_id: str | None = None
    device_id: str | None = None
    capacidad_nominal_kva: float | None = None
    potencia_nominal_kw: float | None = None
    uso_significativo: bool = False
    categoria_uso: str | None = None
    variable_relevante: str | None = None
    orden: int = 0
    # Contrato con la distribuidora: solo tiene sentido en la `acometida` (punto de
    # suministro). Los medidores aguas abajo lo heredan por el árbol.
    categoria_tarifaria: str | None = None
    distribuidora: str | None = None
    esquema_potencia: str | None = None
    capacidad_convenida_kw: float | None = None
    potencia_contratada_punta_kw: float | None = None
    potencia_contratada_fuera_punta_kw: float | None = None
    penalizacion_reactiva_aplica: bool | None = None
    fuente_dato: str | None = None
    notas_metrologicas: str | None = None
    coordenadas: CoordenadasNodoUnifilar | None = None
    metadatos_placa: MetadatosPlaca | None = None
    interruptor_cabecera: InterruptorCabecera | None = None
    es_pasante: bool = False
    creado_en: datetime = field(default_factory=ahora_utc)
    actualizado_en: datetime = field(default_factory=ahora_utc)

    @property
    def esquema_acometida(self) -> "EsquemaAcometida | None":
        if self.tipo != TipoNodoUnifilar.ACOMETIDA:
            return None
        dist = self.distribuidora or "edesur"
        esq = self.esquema_potencia or (
            EsquemaPotencia.CAPACIDAD_UNICA.value
            if self.capacidad_convenida_kw is not None
            else EsquemaPotencia.POR_FRANJA.value
        )
        return EsquemaAcometida(
            distribuidora=dist,
            esquema_potencia=esq,
            capacidad_convenida_kw=self.capacidad_convenida_kw,
            potencia_contratada_punta_kw=self.potencia_contratada_punta_kw,
            potencia_contratada_fuera_punta_kw=self.potencia_contratada_fuera_punta_kw,
            categoria_tarifaria=self.categoria_tarifaria,
            penalizacion_reactiva_aplica=self.penalizacion_reactiva_aplica is not False,
        )


@dataclass
class ActivoUnifilar:
    """Nodo intermedio o activo del diagrama unifilar (arquitectura híbrida, persistido en MySQL, issue #296)."""

    id: str
    planta_id: str
    nombre: str
    tipo: TipoActivoUnifilar
    tension_nominal_v: float
    parent_id: str | None = None
    device_id: str | None = None
    potencia_nominal_kw: float | None = None
    capacidad_nominal_kva: float | None = None
    categoria_uso: str | None = None
    uso_significativo: bool = False
    posicion_x: float | None = None
    posicion_y: float | None = None
    ancho: float | None = None
    alto: float | None = None
    orden: int = 0
    potencia_contratada_punta_kw: float | None = None
    potencia_contratada_fuera_punta_kw: float | None = None
    capacidad_convenida_kw: float | None = None
    esquema_potencia: str | None = None
    categoria_tarifaria: str | None = None
    distribuidora: str | None = None
    penalizacion_reactiva_aplica: bool | None = None
    interruptor_cabecera: InterruptorCabecera | None = None
    metadatos_placa: MetadatosPlaca | None = None
    fuente_dato: str | None = None
    notas_metrologicas: str | None = None
    orientacion: str | None = None
    es_pasante: bool = False
    creado_en: datetime = field(default_factory=ahora_utc)
    actualizado_en: datetime = field(default_factory=ahora_utc)


@dataclass(frozen=True)
class EsquemaAcometida:
    """Esquema de potencia contractual de acometida/suministro (M-1)."""

    distribuidora: DistribuidoraElectrica | str
    esquema_potencia: EsquemaPotencia | str
    capacidad_convenida_kw: float | None = None
    potencia_contratada_punta_kw: float | None = None
    potencia_contratada_fuera_punta_kw: float | None = None
    categoria_tarifaria: str | None = None
    penalizacion_reactiva_aplica: bool = True


@dataclass(frozen=True)
class InstalacionMedidor:
    """Datos de puesta en servicio de un medidor, declarados en el YAML (dato maestro).

    Cada campo es opcional: solo lo declarado gobierna; lo no declarado sigue
    saliendo de MySQL. Un campo declarado no puede modificarse por `PATCH`.
    """

    dispositivo_id: str
    tag_ubicacion: str | None = None
    tipo_instalacion: str | None = None
    fases_con_ti: str | None = None
    ct_fases_invertidas: str | None = None
    correccion_angular_fases: str | None = None
    invertido: bool | None = None
    orden_fases: list[str] | None = None
    # Corriente nominal real del TI por fase (A), p. ej. {"R": 100.0}. Base del umbral de fiabilidad del THD_I.
    corriente_nominal_ti_a: dict[str, float] | None = None

    def campos_declarados(self) -> set[str]:
        return {
            campo
            for campo, valor in (
                ("ubicacion_tag", self.tag_ubicacion),
                ("tipo_instalacion", self.tipo_instalacion),
                ("fases_con_ti", self.fases_con_ti),
                ("ct_fases_invertidas", self.ct_fases_invertidas),
                ("correccion_angular_fases", self.correccion_angular_fases),
                ("invertido", self.invertido),
                ("orden_fases", self.orden_fases),
                ("corriente_nominal_ti_a", self.corriente_nominal_ti_a),
            )
            if valor is not None
        }


@dataclass
class ZonaPlanta:
    id: str
    planta_id: str
    nombre: str
    coordenadas: CoordenadasZona
    creado_en: datetime = field(default_factory=ahora_utc)
    actualizado_en: datetime = field(default_factory=ahora_utc)


@dataclass
class DispositivoLayout:
    id: str
    planta_id: str
    device_id: str
    posicion: PosicionLayout
    zona_id: str | None = None
    creado_en: datetime = field(default_factory=ahora_utc)
    actualizado_en: datetime = field(default_factory=ahora_utc)


@dataclass
class UnifilarPlanta:
    planta_id: str
    nombre_planta: str
    nodos: list[NodoUnifilar] = field(default_factory=list)


@dataclass
class LayoutPlanta:
    planta_id: str
    nombre_planta: str
    plano_svg_url: str | None = None
    zonas: list[ZonaPlanta] = field(default_factory=list)
    dispositivos: list[DispositivoLayout] = field(default_factory=list)


def estado_segun_vigencia(esta_activo: bool, estado: EstadoDispositivo) -> EstadoDispositivo:
    """Un equipo desactivado nunca figura ONLINE, publique o no (#552)."""
    if not esta_activo and estado == EstadoDispositivo.ONLINE:
        return EstadoDispositivo.OFFLINE
    return estado


@dataclass
class Dispositivo:
    id: str
    device_uid: MacAddress
    nombre: str
    modelo: str = "SmartPlus"
    # Medidor interno dentro de la MAC (Pro15: 0 y 1). Equipos de un solo medidor: 0.
    medidor_id: int = 0
    planta_id: str | None = None
    numero_serie: str | None = None
    version_hw: str | None = None
    version_fw: str | None = None
    ubicacion_tag: str | None = None
    esta_activo: bool = True
    estado: EstadoDispositivo = EstadoDispositivo.OFFLINE
    visto_por_ultima_vez: datetime | None = None
    tipo_instalacion: str = "CONSUMO"
    fases_con_ti: str = "R,S,T"
    ct_fases_invertidas: str = ""
    correccion_angular_fases: str = ""
    invertido: bool = False
    orden_fases: list[str] | None = None
    tarifa: str | None = None
    categoria_tarifaria: str | None = "T2"
    penalizacion_reactiva_aplica: bool = True
    # Derivada del nodo del unifilar que este medidor mide (data/organizaciones.yml).
    # No se persiste en MySQL: la resuelve DatosMaestrosMedidorService en cada lectura.
    tension_nominal_v: float | None = None
    # Derivada del YAML (InstalacionMedidor), no se persiste en MySQL.
    corriente_nominal_ti_a: dict[str, float] | None = None
    creado_en: datetime = field(default_factory=ahora_utc)
    actualizado_en: datetime = field(default_factory=ahora_utc)

    @property
    def online(self) -> bool:
        return self.estado == EstadoDispositivo.ONLINE

    def marcar_online(self, timestamp: datetime | None = None) -> None:
        self.estado = EstadoDispositivo.ONLINE
        nuevo_timestamp = timestamp or ahora_utc()
        if self.visto_por_ultima_vez is None:
            self.visto_por_ultima_vez = nuevo_timestamp
        else:
            t_nuevo = nuevo_timestamp if nuevo_timestamp.tzinfo else nuevo_timestamp.replace(tzinfo=timezone.utc)
            t_actual = (
                self.visto_por_ultima_vez
                if self.visto_por_ultima_vez.tzinfo
                else self.visto_por_ultima_vez.replace(tzinfo=timezone.utc)
            )
            if t_nuevo > t_actual:
                self.visto_por_ultima_vez = nuevo_timestamp

    def marcar_offline(self) -> None:
        self.estado = EstadoDispositivo.OFFLINE


@dataclass(frozen=True)
class MedicionFase:
    tension: Tension | None = None
    corriente: Corriente | None = None
    potencia_activa: PotenciaActiva | None = None
    potencia_reactiva: PotenciaReactiva | None = None
    potencia_aparente: PotenciaAparente | None = None
    factor_potencia: FactorPotencia | None = None
    thd_v_porcentaje: float | None = None
    thd_i_porcentaje: float | None = None
    thd_v_pct: float | None = None
    thd_i_pct: float | None = None
    angulo_correccion: float | None = None


@dataclass(frozen=True)
class LecturaInstantanea:
    id: int | None
    dispositivo_id: str
    registrado_en: datetime
    fase_r: MedicionFase
    fase_s: MedicionFase
    fase_t: MedicionFase
    potencia_activa_total: PotenciaActiva | None = None
    potencia_reactiva_total: PotenciaReactiva | None = None
    potencia_aparente_total: PotenciaAparente | None = None
    factor_potencia_total: FactorPotencia | None = None
    desbalance_tension_porcentaje: float | None = None
    corriente_neutro_estimada: Corriente | None = None
    voltage_linea_V: float | None = None
    tension_neutro_estimada: float | None = None
    thd_v_promedio_porcentaje: float | None = None
    thd_i_total_porcentaje: float | None = None
    thd_v_promedio_pct: float | None = None
    thd_i_total_pct: float | None = None
    diagnostico_instalacion: DiagnosticoInstalacion | None = None


@dataclass(frozen=True)
class AcumuladoEnergia:
    id: int | None
    dispositivo_id: str
    registrado_en: datetime
    energia_activa_neta: EnergiaActiva | None = None
    energia_reactiva_neta: EnergiaReactiva | None = None
    energia_activa_importada: EnergiaActiva | None = None
    energia_activa_exportada: EnergiaActiva | None = None
    energia_reactiva_importada: EnergiaReactiva | None = None
    energia_reactiva_exportada: EnergiaReactiva | None = None
    fuente: str | None = None
    """Subtópico MQTT de origen: "energyio" (registro total del equipo, prioritario)
    o "acc" (suma de fases, respaldo). None para lecturas sin fuente rastreada."""


@dataclass(frozen=True)
class EnergiaAgregada:
    """Consumo de energía de un periodo (día o mes), calculado como delta del contador acumulado.

    ``energia_activa_neta_kwh`` es ``None`` en el primer periodo, que no tiene un
    periodo anterior como referencia: la UI omite esa barra en vez de inventar un valor.

    ``periodos_sin_datos_previos`` cuenta los periodos completos sin ningún acumulado entre el
    anterior con dato y este: el delta de este periodo incluye también el consumo de esos periodos
    (#18: el 14/09 de Alfa sumó 19 780 kWh de 41,5 h sin datos). 0 en el caso normal.
    """

    periodo: date
    energia_activa_neta_kwh: float | None = None
    periodos_sin_datos_previos: int = 0


@dataclass(frozen=True)
class LogEstadoDispositivo:
    id: int | None
    dispositivo_id: str
    registrado_en: datetime
    wifi_rssi_dbm: int | None = None
    wifi_calidad: int | None = None
    direccion_ip: str | None = None
    tiempo_activo_segundos: int | None = None
    payload_bruto: dict[str, Any] | None = None


@dataclass
class AlertaDispositivo:
    id: int | None
    dispositivo_id: str
    tipo_alerta: str
    severidad: SeveridadAlerta
    mensaje: str
    esta_resuelta: bool = False
    disparada_en: datetime = field(default_factory=ahora_utc)
    resuelta_en: datetime | None = None
    fase: str | None = None
    valor_medido: float | None = None
    valor_umbral: float | None = None
    unidad: str | None = None
    categoria: str | None = None
    observaciones: str | None = None
    # Una alerta abierta se actualiza en cada nueva detección en vez de abrir otra (#19).
    ultima_deteccion_en: datetime | None = None
    ocurrencias: int = 1
    aviso_correo: EstadoAvisoCorte | None = None

    def es_equivalente(self, otra: "AlertaDispositivo") -> bool:
        """Misma condición del mismo medidor: dispositivo, tipo y fase (BAJA_TENSION en R y en S son distintas)."""
        return (self.dispositivo_id, self.tipo_alerta, self.fase) == (otra.dispositivo_id, otra.tipo_alerta, otra.fase)

    def registrar_reincidencia(self, nueva: "AlertaDispositivo") -> None:
        """Absorbe una nueva detección de la misma condición: conserva el inicio y actualiza los valores."""
        self.ocurrencias += 1
        self.ultima_deteccion_en = nueva.disparada_en
        self.mensaje = nueva.mensaje
        self.severidad = nueva.severidad
        self.valor_medido = nueva.valor_medido
        self.valor_umbral = nueva.valor_umbral

    @property
    def duracion_segundos(self) -> float | None:
        if self.resuelta_en and self.disparada_en:
            return max(0.0, round((self.resuelta_en - self.disparada_en).total_seconds(), 1))
        return None

    def anotar_aviso_de_vuelta(self) -> None:
        """Deja pendiente el correo de vuelta. Si el de corte no salió, los dos van en uno solo (#322).

        Una alerta sin estado se abrió antes de #322 o sin destinatarios: igual se avisa que el equipo volvió.
        """
        self.aviso_correo = (
            EstadoAvisoCorte.CORTE_Y_VUELTA_PENDIENTE
            if self.aviso_correo is EstadoAvisoCorte.CORTE_PENDIENTE
            else EstadoAvisoCorte.VUELTA_PENDIENTE
        )

    def marcar_resuelta(self, timestamp: datetime | None = None, observaciones: str | None = None) -> None:
        self.esta_resuelta = True
        self.resuelta_en = timestamp or ahora_utc()
        if observaciones is not None:
            self.observaciones = observaciones
