"""src/domain/telemetria/ports.py."""

from abc import ABC, abstractmethod
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from src.domain.sge.entities import FacturaDistribuidora
from src.domain.telemetria.entities import (
    ActivoUnifilar,
    AcumuladoEnergia,
    AlertaDispositivo,
    Dispositivo,
    DispositivoLayout,
    InstalacionMedidor,
    LecturaInstantanea,
    LogEstadoDispositivo,
    NodoUnifilar,
    Organizacion,
    Planta,
    PlanTelemetria,
    Suscripcion,
    ZonaPlanta,
)
from src.domain.telemetria.factura_distribuidora import (
    FacturaDistribuidora as FacturaDistribuidoraSQL,
)
from src.domain.telemetria.servicios.harmonics_thd import ThdFase
from src.domain.telemetria.value_objects import (
    EstadoDispositivo,
    LecturaPotenciaTemporal,
    MacAddress,
)


class RepositorioDispositivosPort(ABC):
    @abstractmethod
    def obtener_por_id(self, dispositivo_id: str) -> Dispositivo | None:
        pass

    @abstractmethod
    def obtener_por_uid(self, uid: MacAddress, medidor_id: int = 0) -> Dispositivo | None:
        """Medidor `medidor_id` dentro de la MAC. Con (uid, medidor_id) la fila es única: nunca devuelve otra."""
        pass

    @abstractmethod
    def listar(self, planta_id: str | None = None, organizacion_id: str | None = None) -> list[Dispositivo]:
        pass

    @abstractmethod
    def contar_por_organizacion(self, organizacion_id: str) -> int:
        pass

    @abstractmethod
    def guardar(self, dispositivo: Dispositivo) -> Dispositivo:
        pass

    @abstractmethod
    def actualizar_heartbeat(
        self,
        dispositivo_id: str,
        estado: EstadoDispositivo,
        visto_por_ultima_vez: datetime | None,
        numero_serie: str | None = None,
        version_fw: str | None = None,
        version_hw: str | None = None,
    ) -> None:
        """Actualiza solo el estado operativo del heartbeat (online + último visto + firmware
        opcional). Nunca toca campos administrativos como planta_id/nombre/modelo: a diferencia
        de `guardar()`, este método existe justamente para que el refresco de heartbeat de alta
        frecuencia no pueda pisar una reasignación de planta hecha por fuera del proceso de
        ingesta mientras el dispositivo sigue transmitiendo.
        """
        pass


class RepositorioTelemetriaPort(ABC):
    @abstractmethod
    def guardar_instantanea(self, lectura: LecturaInstantanea) -> None:
        pass

    def actualizar_thd_instantanea(
        self, dispositivo_id: str, momento: datetime, ventana_s: int, thd: dict[str, ThdFase]
    ) -> bool:
        """Completa THDv y THDi por fase en la última fila persistida del dispositivo dentro de
        (momento - ventana_s, momento]. Devuelve False si no hay fila en esa ventana. No es abstracto
        para que los fakes de test no tengan que implementarlo."""
        return False

    @abstractmethod
    def guardar_energia(self, acumulado: AcumuladoEnergia, prioritario: bool = True) -> None:
        """Persiste un acumulado de energía.

        ``prioritario=True`` (fuente ``energyio``, D1) sobreescribe cualquier fila
        existente para el mismo (device_id, recorded_at). ``prioritario=False``
        (fuente ``acc``, respaldo) solo inserta si no había fila — nunca pisa un
        valor de la fuente prioritaria que haya llegado antes.
        """
        pass

    @abstractmethod
    def guardar_log_estado(self, log: LogEstadoDispositivo) -> None:
        pass

    @abstractmethod
    def guardar_alerta(self, alerta: AlertaDispositivo) -> None:
        pass

    @abstractmethod
    def obtener_ultima_instantanea(self, dispositivo_id: str) -> LecturaInstantanea | None:
        pass

    def obtener_ultimas_instantaneas_por_dispositivos(
        self, dispositivos_ids: list[str]
    ) -> dict[str, LecturaInstantanea]:
        """Retorna un mapa dispositivo_id -> última LecturaInstantanea para una lista de IDs."""
        resultado: dict[str, LecturaInstantanea] = {}
        for d_id in dispositivos_ids:
            lectura = self.obtener_ultima_instantanea(d_id)
            if lectura is not None:
                resultado[d_id] = lectura
        return resultado

    @abstractmethod
    def obtener_ultimo_acumulado(self, dispositivo_id: str) -> AcumuladoEnergia | None:
        pass

    def obtener_ultimos_acumulados_por_dispositivos(self, dispositivos_ids: list[str]) -> dict[str, AcumuladoEnergia]:
        """Retorna un mapa dispositivo_id -> último AcumuladoEnergia para una lista de IDs."""
        resultado: dict[str, AcumuladoEnergia] = {}
        for d_id in dispositivos_ids:
            acumulado = self.obtener_ultimo_acumulado(d_id)
            if acumulado is not None:
                resultado[d_id] = acumulado
        return resultado

    @abstractmethod
    def listar_instantaneas(
        self,
        dispositivo_id: str,
        limite: int,
        desde: datetime | None = None,
        hasta: datetime | None = None,
    ) -> list[LecturaInstantanea]:
        pass

    def iterar_instantaneas(
        self,
        dispositivo_id: str,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        limite: int = 10000,
        chunk_size: int = 500,
    ) -> Iterator[LecturaInstantanea]:
        yield from self.listar_instantaneas(dispositivo_id, limite=limite, desde=desde, hasta=hasta)

    @abstractmethod
    def listar_energias(
        self,
        dispositivo_id: str,
        limite: int,
        desde: datetime | None = None,
    ) -> list[AcumuladoEnergia]:
        pass

    @abstractmethod
    def listar_ultimos_acumulados_por_periodo(
        self,
        dispositivo_id: str,
        desde: datetime | None = None,
        granularidad: str = "day",
        zona: str = "UTC",
    ) -> list[AcumuladoEnergia]:
        """Un acumulado por periodo (el último recibido), no la serie completa.

        Reemplaza la carga de la serie cruda para agregación: el "último del
        periodo" se resuelve en SQL (ROW_NUMBER particionado por periodo local),
        de modo que un dispositivo con meses de datos a cadencia de segundos
        devuelve como máximo un puñado de filas en vez de cientos de miles.
        """
        pass

    @abstractmethod
    def listar_potencias_para_histograma(
        self,
        dispositivo_id: str,
        desde: datetime,
        limite: int | None = None,
    ) -> list[LecturaPotenciaTemporal]:
        pass

    # Conteos de la simulación de purga (datamaq#119). No abstractos: los fakes que no simulan
    # no los implementan. Quien los llame sin implementarlos recibe NotImplementedError.
    def contar_instantaneas_anteriores_a(self, fecha_limite: datetime) -> int:
        raise NotImplementedError("contar_instantaneas_anteriores_a no implementado en este repositorio")

    def contar_energias_anteriores_a(self, fecha_limite: datetime) -> int:
        raise NotImplementedError("contar_energias_anteriores_a no implementado en este repositorio")

    def contar_status_logs_anteriores_a(self, fecha_limite: datetime) -> int:
        raise NotImplementedError("contar_status_logs_anteriores_a no implementado en este repositorio")

    def contar_alertas_resueltas_anteriores_a(self, fecha_limite: datetime) -> int:
        raise NotImplementedError("contar_alertas_resueltas_anteriores_a no implementado en este repositorio")

    @abstractmethod
    def purgar_instantaneas_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        pass

    @abstractmethod
    def purgar_energias_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        pass

    @abstractmethod
    def purgar_status_logs_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        pass

    @abstractmethod
    def purgar_alertas_resueltas_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        pass

    @abstractmethod
    def listar_alertas(
        self,
        dispositivo_id: str | None = None,
        solo_abiertas: bool = False,
        severidad: str | None = None,
        limite: int = 100,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        organizacion_id: str | None = None,
    ) -> list[AlertaDispositivo]:
        """Con `organizacion_id`, solo alertas de dispositivos de plantas de esa organización."""
        pass

    @abstractmethod
    def obtener_alerta_por_id(self, alerta_id: int) -> AlertaDispositivo | None:
        pass

    @abstractmethod
    def guardar_anomalia(self, device_id: str, error_s: float, recorded_at: datetime) -> None:
        """Guarda flag de coherencia baja en telemetria_anomalias (Capa 1)."""
        pass

    @abstractmethod
    def obtener_error_promedio(self, device_id: str, desde: datetime, hasta: datetime) -> float | None:
        """Calcula promedio de error_s en rango (Capa 2: Gauntlet).

        Devuelve None si sin datos en el rango.
        """
        pass

    @abstractmethod
    def obtener_potencia_bucketizada(
        self, device_ids: list[str], desde: datetime, hasta: datetime, bucket_segundos: int = 300
    ) -> list[float]:
        """Bucketiza y suma potencia activa en SQL, retorna lista de valores para percentil.

        Optimización para P99 con retención ilimitada: evita leer todas las lecturas crudas.
        Cada bucket promedia los registros del intervalo; múltiples dispositivos se suman por bucket.

        Args:
            device_ids: IDs de dispositivos a agregar (para nodo, múltiples).
            desde: Inicio de ventana.
            hasta: Fin de ventana.
            bucket_segundos: Tamaño del bucket (default 300 = 5 min).

        Returns:
            Lista de potencias [W] por bucket, lista vacía si sin datos.
        """
        pass


class RepositorioOrganizacionesPort(ABC):
    """Lectura del modelo declarativo de activos (`data/organizaciones.yml`).

    Solo lectura a propósito: la estructura de planta se modifica por commit al
    YAML, no por API. No hay `guardar_*`.
    """

    @abstractmethod
    def obtener_por_id(self, organizacion_id: str) -> Organizacion | None:
        pass

    @abstractmethod
    def listar_organizaciones(self) -> list[Organizacion]:
        pass

    @abstractmethod
    def obtener_planta_por_id(self, planta_id: str) -> Planta | None:
        pass

    @abstractmethod
    def listar_plantas(self, organizacion_id: str | None = None) -> list[Planta]:
        pass

    @abstractmethod
    def obtener_nodos_unifilar(self, planta_id: str) -> list[NodoUnifilar]:
        pass

    @abstractmethod
    def obtener_zonas_planta(self, planta_id: str) -> list[ZonaPlanta]:
        pass

    @abstractmethod
    def obtener_dispositivos_layout(self, planta_id: str) -> list[DispositivoLayout]:
        pass

    @abstractmethod
    def obtener_instalacion_medidor(self, dispositivo_id: str) -> InstalacionMedidor | None:
        """Datos de puesta en servicio declarados para un medidor (`plantas[].medidores[]`), o None."""
        pass

    def obtener_lineas_base_planta(self, planta_id: str) -> list[dict]:
        """Líneas de base energéticas (EnB) declaradas para los nodos de una planta."""
        return []

    def obtener_facturas_planta(self, planta_id: str) -> list[FacturaDistribuidora]:
        """Histórico de facturas de la distribuidora de la planta, orden descendente por período."""
        return []

    def dispositivos_con_energia_desde_potencia_corregida(self) -> frozenset[str]:
        """IDs de medidores que calculan energía a partir de potencia corregida (#93)."""
        return frozenset()


class RepositorioSuscripcionesPort(ABC):
    @abstractmethod
    def obtener_por_organizacion(self, organizacion_id: str) -> Suscripcion | None:
        pass

    @abstractmethod
    def guardar(self, suscripcion: Suscripcion) -> Suscripcion:
        pass

    @abstractmethod
    def listar_vencidas(self, ahora: datetime) -> list[Suscripcion]:
        """Suscripciones con `pro_vence_en` no nulo y ya pasado.

        Idempotente por construcción: `cancelar()` deja `pro_vence_en=None`, así que una
        suscripción ya procesada no vuelve a aparecer en la próxima corrida del cron.
        """
        pass


class RepositorioPlanesPort(ABC):
    @abstractmethod
    def listar_planes(self) -> list[PlanTelemetria]:
        pass

    @abstractmethod
    def obtener_por_id(self, plan_id: str) -> PlanTelemetria | None:
        pass

    @abstractmethod
    def guardar_plan(self, plan: PlanTelemetria) -> PlanTelemetria:
        pass


class PublicadorEventosPort(ABC):
    @abstractmethod
    def publicar_telemetria_en_vivo(self, topico: str, datos: dict) -> None:
        pass


class BufferTelemetriaEnVivoPort(ABC):
    @abstractmethod
    def obtener(self, dispositivo_id: str) -> list[dict]:
        pass


class LoggerPort(ABC):
    @abstractmethod
    def info(self, evento: str, **kwargs: object) -> None:
        pass

    @abstractmethod
    def warning(self, evento: str, **kwargs: object) -> None:
        pass

    @abstractmethod
    def error(self, evento: str, **kwargs: object) -> None:
        pass

    def exception(self, evento: str, **kwargs: object) -> None:
        """Registra un error incluyendo el traceback activo."""
        self.error(evento, exc_info=True, **kwargs)

    @abstractmethod
    def debug(self, evento: str, **kwargs: object) -> None:
        pass


class NotificadorAlertasPort(ABC):
    @abstractmethod
    def notificar_alerta_critica(
        self,
        alerta: AlertaDispositivo,
        dispositivo: Dispositivo,
        destinatarios: list[str],
    ) -> bool:
        pass


class RepositorioAuditoriaCambiosTIPort(ABC):
    """Lectura de la auditoría de cambios de configuración de TI (TC/TI).

    Devuelve diccionarios planos, no entidades ni modelos ORM, para que la capa de aplicación
    no dependa de la persistencia. Claves de cada registro: id, device_id, tipo_cambio,
    valor_anterior, valor_nuevo, motivo, commit_git, usuario, timestamp.
    """

    @abstractmethod
    def listar(
        self,
        dispositivo_id: str | None,
        tipo_cambio: str | None,
        desde: datetime | None,
        hasta: datetime | None,
        organizacion_id: str | None = None,
        limite: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Cambios más recientes primero. Con ``organizacion_id`` solo los de medidores de plantas de esa organización
        (un medidor sin planta no pertenece a ninguna); ``None`` es SIN filtro y solo lo pide el caso de uso."""
        pass

    @abstractmethod
    def obtener(self, cambio_id: int, organizacion_id: str | None = None) -> dict[str, Any] | None:
        """Registro completo, con la clave ``dispositivo`` (dict con alias, ubicación y config) o None.

        Con ``organizacion_id``, None también si el medidor no es de esa organización. ``None`` es SIN filtro."""
        pass

    def registrar(self, cambio: dict[str, Any]) -> None:
        """Persiste un nuevo registro en auditoria_cambios_ti."""
        raise NotImplementedError("registrar no implementado en este repositorio")


class RepositorioFactoryPort(ABC):
    """Abstract Factory para la familia de repositorios nucleares de telemetría y suscripciones."""

    @abstractmethod
    def dispositivos(self) -> RepositorioDispositivosPort:
        """Crea o provee el repositorio de dispositivos."""
        pass

    @abstractmethod
    def telemetria(self) -> RepositorioTelemetriaPort:
        """Crea o provee el repositorio de lecturas y eventos de telemetría."""
        pass

    @abstractmethod
    def suscripciones(self) -> RepositorioSuscripcionesPort:
        """Crea o provee el repositorio de suscripciones comerciales."""
        pass

    @abstractmethod
    def planes(self) -> RepositorioPlanesPort:
        """Crea o provee el repositorio de planes de telemetría."""
        pass


class NotificadoresFactoryPort(ABC):
    """Abstract Factory para la familia de salida de eventos y notificaciones."""

    @abstractmethod
    def notificador_alertas(self) -> NotificadorAlertasPort:
        """Crea o provee el notificador de alertas (email/notificaciones externas)."""
        pass

    @abstractmethod
    def publicador_eventos(self) -> PublicadorEventosPort:
        """Crea o provee el publicador de eventos y telemetría en tiempo real."""
        pass


class RepositorioFacturasDistribuidoraPort(ABC):
    """Puerto de persistencia para facturas de distribuidora eléctrica (Fase 2)."""

    @abstractmethod
    def guardar(self, factura: FacturaDistribuidoraSQL) -> FacturaDistribuidoraSQL:
        """Guarda o actualiza una factura de distribuidora."""
        pass

    @abstractmethod
    def obtener_por_planta_y_periodo(
        self, planta_id: str, periodo: str, acometida_id: str | None = None
    ) -> FacturaDistribuidoraSQL | None:
        """Obtiene una factura por planta y período (opcionalmente acometida)."""
        pass

    @abstractmethod
    def listar_por_planta(self, planta_id: str) -> list[FacturaDistribuidoraSQL]:
        """Obtiene las facturas de una planta ordenadas descendentemente por período."""


class RepositorioActivosUnifilarPort(ABC):
    """Puerto de persistencia para la capa relacional mutable del árbol unifilar (MySQL, issue #296)."""

    @abstractmethod
    def guardar(self, activo: ActivoUnifilar) -> ActivoUnifilar:
        """Guarda o actualiza un activo unifilar mutable."""
        pass

    @abstractmethod
    def obtener_por_id(self, activo_id: str) -> ActivoUnifilar | None:
        """Obtiene un activo unifilar por su identificador único."""
        pass

    @abstractmethod
    def listar_por_planta(self, planta_id: str) -> list[ActivoUnifilar]:
        """Lista todos los activos unifilares de una planta ordenados."""
        pass

    @abstractmethod
    def eliminar(self, activo_id: str) -> bool:
        """Elimina un activo unifilar mutable. Retorna True si existía y fue eliminado."""
        pass
