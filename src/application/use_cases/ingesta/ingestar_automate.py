"""src/application/use_cases/ingesta/ingestar_automate.py — Ingesta del Automate 24V-4M (issue #289).

- `data/up` (fw V1.4.1) guarda los valores crudos de las variables del diagrama (#540, #546).
- Procesa `inst/io`, `rt/io` y `datalogger` en formato `{id, t, v}`. `onoff` y `status` solo actualizan el heartbeat,
  salvo un aviso de desconexión en `onoff`, que registra OFFLINE.
- Lo que no se sabe interpretar se avisa (acotado) y se descarta.
- Usa la marca de tiempo del equipo (UTC, milisegundos), no la hora de llegada. Si el desvío contra el
  servidor supera `desvio_maximo_s`, la fila queda marcada y se registra una advertencia.
- Cuenta FLANCOS, no niveles: un mensaje periódico con nivel alto sostenido no suma impulsos.
- Las entradas conectadas a un contactor (una carga con `canal_entrada`) guardan sus cambios de estado
  en `estados_entrada_automate` y NO alimentan la potencia simulada `ppm*10`.
- El canal 1 sin contactor conserva el conteo de producción de bolsas (defecto de la guía de planta).

El estado de flancos, secuencia y cadencia vive a nivel de clase: el listener crea un caso de uso por
mensaje, y un estado por instancia se perdería en cada uno.
"""

import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, ClassVar, NamedTuple

from src.application.use_cases.gestionar_disponibilidad import GestionarDisponibilidadUseCase
from src.application.use_cases.ingesta.avisos_automate import AVISOS, campos_seguros
from src.application.use_cases.ingesta.cadencia_automate import CalculadorCadenciaProduccionService, ControlSecuencia
from src.application.use_cases.ingesta.conectividad_automate import (
    es_aviso_de_desconexion,
    mac_de_automate,
    registrar_transicion,
)
from src.application.use_cases.ingesta.contador_produccion_automate import ContadorProduccionAutomate
from src.application.use_cases.ingesta.lecturas_automate import (
    UN_MILISEGUNDO,
    IngestorVariablesAutomate,
    RegistroCanal,
    avisar_formato_sin_soporte,
    desvio_de_reloj_s,
    es_otro_flanco_del_mismo_segundo,
    registros_de_puertos,
    separar_mismo_instante,
)
from src.domain.automate.entities import EstadoEntradaAutomate
from src.domain.automate.ports import (
    RepositorioEstadosEntradaAutomatePort,
    RepositorioLecturasVariableAutomatePort,
    RepositorioProduccionAutomatePort,
    RepositorioTransicionesConectividadPort,
)
from src.domain.automate.value_objects import FuenteEstadoAutomate, OrigenTransicionConectividad, VariablesAutomate
from src.domain.cargas.entities import Carga
from src.domain.cargas.ports import RepositorioCargasPort
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.ports import LoggerPort, RepositorioDispositivosPort
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress

# Canal de producción de bolsas que la guía de planta cuenta por pulsos, cuando no hay contactor conectado.
PUERTO_PRODUCCION_LEGADO = 1
DESVIO_MAXIMO_S_POR_DEFECTO = 5.0
# La búsqueda de la carga por canal se repite en cada lectura (ráfaga: cada 1 a 5 s). Se cachea este tiempo.
TTL_CACHE_CANAL_S = 60.0
_FUENTE_POR_SUBTOPICO: dict[tuple[str, str], FuenteEstadoAutomate] = {
    ("inst", "io"): FuenteEstadoAutomate.INST,
    ("rt", "io"): FuenteEstadoAutomate.RT,
}
# El buffer del datalogger es `datalogger/v1` (sin subtópico secundario `io`).
_SUBTOPICO_DATALOGGER = "datalogger"


class _Conocido(NamedTuple):
    activo: bool
    t_utc: datetime


class IngestarAutomateUseCase:
    _device_cache: ClassVar[dict[str, Dispositivo]] = {}
    _lock: ClassVar[threading.Lock] = threading.Lock()
    _conocidos: ClassVar[dict[tuple[str, int], _Conocido]] = {}
    _secuencia: ClassVar[ControlSecuencia] = ControlSecuencia()
    _calculador_compartido: ClassVar[CalculadorCadenciaProduccionService | None] = None
    # Carga conectada a cada canal (None si no hay) y hasta cuándo sirve el dato (reloj monótono).
    _cargas_por_canal: ClassVar[dict[tuple[str, int], tuple[Carga | None, float]]] = {}

    def __init__(
        self,
        repo_dispositivos: RepositorioDispositivosPort,
        disponibilidad_use_case: GestionarDisponibilidadUseCase | None = None,
        logger: LoggerPort | None = None,
        permitir_auto_registro: bool = True,
        calculador_cadencia: CalculadorCadenciaProduccionService | None = None,
        repo_cargas: RepositorioCargasPort | None = None,
        repo_estados: RepositorioEstadosEntradaAutomatePort | None = None,
        desvio_maximo_s: float = DESVIO_MAXIMO_S_POR_DEFECTO,
        zona_automate: str = "UTC",
        repo_produccion: RepositorioProduccionAutomatePort | None = None,
        repo_transiciones: RepositorioTransicionesConectividadPort | None = None,
        repo_lecturas: RepositorioLecturasVariableAutomatePort | None = None,
        variables: VariablesAutomate | None = None,
    ) -> None:
        self.repo_dispositivos = repo_dispositivos
        self.disponibilidad_use_case = disponibilidad_use_case
        self.logger = logger
        self.permitir_auto_registro = permitir_auto_registro
        self.calculador_cadencia = calculador_cadencia or self._calculador_de_proceso()
        self.repo_cargas = repo_cargas
        self.repo_estados = repo_estados
        self.desvio_maximo_s = desvio_maximo_s
        self.zona_automate = zona_automate
        self.contador_produccion = ContadorProduccionAutomate(repo_produccion) if repo_produccion else None
        self.repo_transiciones = repo_transiciones
        self.ingestor_variables = IngestorVariablesAutomate(
            repo_lecturas, variables or VariablesAutomate(), zona_automate, logger
        )

    @classmethod
    def _calculador_de_proceso(cls) -> CalculadorCadenciaProduccionService:
        with cls._lock:
            if cls._calculador_compartido is None:
                cls._calculador_compartido = CalculadorCadenciaProduccionService()
            return cls._calculador_compartido

    @classmethod
    def limpiar_estado(cls) -> None:
        """Vacía el estado de proceso (cachés, flancos conocidos, secuencias, cadencia). Para tests."""
        with cls._lock:
            cls._device_cache.clear()
            cls._conocidos.clear()
            cls._secuencia = ControlSecuencia()
            cls._calculador_compartido = None
            cls._cargas_por_canal.clear()
            ContadorProduccionAutomate.limpiar()
            AVISOS.limpiar()

    @classmethod
    def invalidar_equipo(cls, mac_valor: str) -> None:
        with cls._lock:
            cls._device_cache.pop(mac_valor, None)

    def _obtener_o_crear_dispositivo(self, device_uid_raw: str, ahora: datetime) -> Dispositivo | None:
        mac_vo = mac_de_automate(device_uid_raw)
        if mac_vo is None:
            # UID recibido por MQTT sin formato MAC válido: se ignora el registro automático.
            return None

        with self._lock:
            if mac_vo.valor in self._device_cache:
                disp = self._device_cache[mac_vo.valor]
                if disp.esta_activo:
                    disp.marcar_online(ahora)
                return disp

            disp = self.repo_dispositivos.obtener_por_uid(
                mac_vo
            )  # Automate: un solo medidor por MAC (default del puerto)
            if not disp:
                if not self.permitir_auto_registro:
                    return None
                saved = _crear_dispositivo_automate(self.repo_dispositivos, mac_vo, ahora)
                self._device_cache[mac_vo.valor] = saved
                return saved
            if not disp.esta_activo:
                return disp
            disp.marcar_online(ahora)
            saved = self.repo_dispositivos.guardar(disp)
            self._device_cache[mac_vo.valor] = saved
            return saved

    def ejecutar(self, topico: str, payload: Any) -> None:
        partes = topico.split("/")
        if len(partes) < 3:
            return

        device_uid_raw = partes[1]
        subtopico = partes[2] if len(partes) > 2 else ""
        subtopico_secundario = partes[3] if len(partes) > 3 else ""

        ahora = datetime.now(timezone.utc)
        if subtopico == "onoff" and es_aviso_de_desconexion(payload):
            self._registrar_desconexion(device_uid_raw, payload, ahora)
            return
        dispositivo = self._obtener_o_crear_dispositivo(device_uid_raw, ahora)
        if not dispositivo:
            AVISOS.avisar(self.logger, "automate_sin_dispositivo", (device_uid_raw,), subtopico=subtopico)
            return
        if not dispositivo.esta_activo:
            AVISOS.avisar(self.logger, "automate_descartado_inactivo", (dispositivo.id,), subtopico=subtopico)
            return

        dispositivo.marcar_online(ahora)
        registrar_transicion(
            self.repo_transiciones,
            dispositivo.id,
            EstadoDispositivo.ONLINE,
            ahora,
            OrigenTransicionConectividad.HEARTBEAT,
        )
        self.repo_dispositivos.actualizar_heartbeat(
            dispositivo.id,
            dispositivo.estado,
            ahora,
        )

        if subtopico == "onoff":
            self._registrar_onoff(dispositivo.id, payload)
            return
        self._procesar_contenido(dispositivo, subtopico, subtopico_secundario, payload, ahora)

    def _procesar_contenido(
        self, dispositivo: Dispositivo, subtopico: str, secundario: str, payload: Any, ahora: datetime
    ) -> None:
        if subtopico == "status":
            return  # solo presencia, ya registrada; trae datos de red que no se guardan ni se registran
        formato = subtopico if subtopico == _SUBTOPICO_DATALOGGER else f"{subtopico}/{secundario}"
        if (subtopico, secundario) == ("data", "up"):
            fuente = FuenteEstadoAutomate.DATA_UP
            registros = self.ingestor_variables.ejecutar(dispositivo.id, payload, ahora)
        else:
            conocida = _FUENTE_POR_SUBTOPICO.get((subtopico, secundario))
            if subtopico == _SUBTOPICO_DATALOGGER:
                conocida = FuenteEstadoAutomate.DATALOGGER
            if conocida is None:  # inst/block y demás: sin muestras de su estructura
                avisar_formato_sin_soporte(self.logger, dispositivo.id, formato, payload)
                return
            fuente = conocida
            registros = registros_de_puertos(payload, self.zona_automate, formato, dispositivo.id, self.logger)
        for registro in separar_mismo_instante(registros):
            self._procesar_registro(dispositivo, registro, fuente, ahora)

    def _registrar_desconexion(self, device_uid_raw: str, payload: Any, ahora: datetime) -> None:
        """El aviso de desconexión lo publica el broker (LWT): no cuenta como presencia del equipo."""
        mac = mac_de_automate(device_uid_raw)
        dispositivo = self.repo_dispositivos.obtener_por_uid(mac) if mac is not None else None
        if dispositivo is None:
            return
        if not dispositivo.esta_activo:
            AVISOS.avisar(self.logger, "automate_descartado_inactivo", (dispositivo.id,), subtopico="onoff")
            return
        registrar_transicion(
            self.repo_transiciones,
            dispositivo.id,
            EstadoDispositivo.OFFLINE,
            ahora,
            OrigenTransicionConectividad.LWT,
        )
        visto = dispositivo.visto_por_ultima_vez or ahora
        self.repo_dispositivos.actualizar_heartbeat(dispositivo.id, EstadoDispositivo.OFFLINE, visto)
        self._registrar_onoff(dispositivo.id, payload)

    def _registrar_onoff(self, dispositivo_id: str, payload: Any) -> None:
        if self.logger:
            self.logger.info("automate_onoff", dispositivo_id=dispositivo_id, campos=campos_seguros(payload))

    def _procesar_registro(
        self, dispositivo: Dispositivo, registro: RegistroCanal, fuente: FuenteEstadoAutomate, ahora: datetime
    ) -> None:
        self._registrar_secuencia(dispositivo.id, registro.seq)
        desviado = self._advertir_desvio(dispositivo.id, registro, ahora, fuente)

        previo = self._conocido(dispositivo.id, registro.canal)
        carga = self._carga_de_canal(dispositivo.id, registro.canal)
        # El nivel crudo se interpreta según el cableado del canal: 1 o 0 es «contacto cerrado» (issue #289).
        activo = registro.nivel == (bool(carga.nivel_activo) if carga is not None else True)
        if previo is not None and registro.t_utc <= previo.t_utc:
            if activo == previo.activo or not es_otro_flanco_del_mismo_segundo(registro.t_utc, previo.t_utc):
                self._avisar_atrasado(dispositivo.id, registro, activo != previo.activo)
                return  # repetido o atrasado: no cambia lo que ya se sabe del canal
            # Otro flanco con la misma `t` en un mensaje posterior (resolución de 1 s, #540).
            registro = registro._replace(t_utc=previo.t_utc + UN_MILISEGUNDO)
        cambio = previo is None or previo.activo != activo
        self._recordar(dispositivo.id, registro.canal, activo, registro.t_utc)

        if carga is not None:
            if cambio and self.repo_estados is not None:
                self.repo_estados.guardar(
                    EstadoEntradaAutomate(
                        dispositivo_id=dispositivo.id,
                        canal=registro.canal,
                        valor=activo,
                        t_utc=registro.t_utc,
                        fuente=fuente,
                        recibido_en=ahora,
                        seq=registro.seq,
                        desvio_reloj=desviado,
                        hora_confiable=registro.confiable,
                    )
                )
            return
        # Con `data/up` la producción sale del acumulado del equipo (#546): contar flancos la duplicaría.
        if fuente is FuenteEstadoAutomate.DATA_UP:
            return
        if registro.canal == PUERTO_PRODUCCION_LEGADO and previo is not None and activo and not previo.activo:
            self._contar_impulso_legado(dispositivo, registro, fuente, ahora)

    def _avisar_atrasado(self, dispositivo_id: str, registro: RegistroCanal, distinto: bool) -> None:
        """Un reenvío repite el nivel; uno distinto con hora vieja es una lectura que no se puede ubicar."""
        if distinto:
            clave = (dispositivo_id, str(registro.canal))
            AVISOS.avisar(self.logger, "automate_flanco_atrasado", clave, canal=registro.canal)

    def _registrar_secuencia(self, dispositivo_id: str, seq: int | None) -> None:
        if seq is None:
            return
        faltantes = self._secuencia.registrar(dispositivo_id, seq)
        if faltantes and self.logger:
            self.logger.warning("automate_seq_perdidos", dispositivo_id=dispositivo_id, faltantes=faltantes)

    def _advertir_desvio(
        self, dispositivo_id: str, registro: RegistroCanal, ahora: datetime, fuente: FuenteEstadoAutomate
    ) -> bool:
        """True si la marca del equipo se aparta del reloj del servidor más de lo permitido."""
        desvio = desvio_de_reloj_s(registro, ahora, fuente)
        if desvio <= self.desvio_maximo_s:
            return False
        if self.logger:
            self.logger.warning("automate_desvio_reloj", dispositivo_id=dispositivo_id, desvio_s=round(desvio, 3))
        return True

    def _contar_impulso_legado(
        self, dispositivo: Dispositivo, registro: RegistroCanal, fuente: FuenteEstadoAutomate, ahora: datetime
    ) -> None:
        ppm = self.calculador_cadencia.registrar_impulso(dispositivo.id, registro.t_utc)
        nuevo_estado = self.calculador_cadencia.determinar_estado(ppm)
        if self.disponibilidad_use_case:
            self._actualizar_disponibilidad_por_ppm(dispositivo.id, nuevo_estado, ppm, registro.t_utc)
        if self.contador_produccion is not None:
            self.contador_produccion.registrar(
                dispositivo.id, registro.canal, registro.t_utc, registro.confiable, fuente, ahora
            )

    def _carga_de_canal(self, dispositivo_id: str, canal: int) -> Carga | None:
        """Carga conectada al canal, con caché de TTL_CACHE_CANAL_S (también cachea «sin carga»).

        Un cambio en la asignación del canal tarda hasta TTL_CACHE_CANAL_S en verse en la ingesta.
        """
        if self.repo_cargas is None:
            return None
        clave = (dispositivo_id, canal)
        ahora_mono = time.monotonic()
        with self._lock:
            if clave in self._cargas_por_canal:
                carga, vence = self._cargas_por_canal[clave]
                if ahora_mono < vence:
                    return carga
        carga = self.repo_cargas.obtener_por_canal_automate(dispositivo_id, canal)
        with self._lock:
            self._cargas_por_canal[clave] = (carga, ahora_mono + TTL_CACHE_CANAL_S)
        return carga

    def _conocido(self, dispositivo_id: str, canal: int) -> _Conocido | None:
        """Último estado del canal: de la memoria del proceso, o de la base la primera vez."""
        clave = (dispositivo_id, canal)
        with self._lock:
            if clave in self._conocidos:
                return self._conocidos[clave]
        if self.repo_estados is None:
            return None
        ultimo = self.repo_estados.ultimo_estado(dispositivo_id, canal)
        if ultimo is None:
            return None
        conocido = _Conocido(activo=ultimo.valor, t_utc=ultimo.t_utc)
        with self._lock:
            self._conocidos[clave] = conocido
        return conocido

    def _recordar(self, dispositivo_id: str, canal: int, activo: bool, t_utc: datetime) -> None:
        with self._lock:
            self._conocidos[(dispositivo_id, canal)] = _Conocido(activo=activo, t_utc=t_utc)

    def _actualizar_disponibilidad_por_ppm(
        self, dispositivo_id: str, nuevo_estado: str, ppm: float, ahora: datetime
    ) -> None:
        _actualizar_disponibilidad_por_ppm_helper(
            self.disponibilidad_use_case, self.logger, dispositivo_id, nuevo_estado, ppm, ahora
        )


def _actualizar_disponibilidad_por_ppm_helper(
    disponibilidad_use_case: GestionarDisponibilidadUseCase | None,
    logger: LoggerPort | None,
    dispositivo_id: str,
    nuevo_estado: str,
    ppm: float,
    ahora: datetime,
) -> None:
    if not disponibilidad_use_case:
        return
    try:
        potencia_simulada = ppm * 10.0 if nuevo_estado == "MARCHA" else 0.0
        if logger:
            logger.debug(
                "potencia_estimada_por_pulsos",
                dispositivo_id=dispositivo_id,
                potencia_w=potencia_simulada,
                ppm=ppm,
                metodo="potencia estimada por pulsos (ppm*10)",
            )
        disponibilidad_use_case.clasificar_lectura(
            dispositivo_id=dispositivo_id,
            potencia_w=potencia_simulada,
            recorded_at=ahora,
        )
    except Exception as e:
        if logger:
            logger.exception("error_actualizar_disponibilidad_ppm", error=str(e))


def _crear_dispositivo_automate(
    repo_dispositivos: RepositorioDispositivosPort,
    mac_vo: MacAddress,
    ahora: datetime,
) -> Dispositivo:
    nuevo = Dispositivo(
        id=str(uuid.uuid4()),
        device_uid=mac_vo,
        nombre=f"Automate-{mac_vo.valor[-4:]}",
        modelo="Automate24V4M",
        estado=EstadoDispositivo.ONLINE,
        visto_por_ultima_vez=ahora,
    )
    return repo_dispositivos.guardar(nuevo)
