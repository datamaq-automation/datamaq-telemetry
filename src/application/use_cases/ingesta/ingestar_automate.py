"""src/application/use_cases/ingesta/ingestar_automate.py — Ingesta del Automate 24V-4M (issue #289).

- Procesa `inst/io`, `rt/io` y `datalogger`. `onoff` y `status` solo actualizan el heartbeat y se registran.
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
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, ClassVar, NamedTuple

from src.application.use_cases.gestionar_disponibilidad import GestionarDisponibilidadUseCase
from src.domain.automate.entities import EstadoEntradaAutomate, LecturaProduccionAutomate
from src.domain.automate.ports import RepositorioEstadosEntradaAutomatePort, RepositorioProduccionAutomatePort
from src.domain.automate.servicios import a_nivel, interpretar_marca_de_tiempo
from src.domain.automate.value_objects import FuenteEstadoAutomate
from src.domain.cargas.entities import Carga
from src.domain.cargas.ports import RepositorioCargasPort
from src.domain.cargas.value_objects import CANAL_AUTOMATE_MAX, CANAL_AUTOMATE_MIN
from src.domain.disponibilidad.value_objects import EstadoMaquina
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


class CalculadorCadenciaProduccionService:
    """Calcula impulsos por minuto (PPM) en ventana deslizante de 60 segundos."""

    def __init__(self, umbral_marcha_ppm: float = 30.0, ventana_segundos: int = 60) -> None:
        self.umbral_marcha_ppm = umbral_marcha_ppm
        self.ventana_segundos = ventana_segundos
        self._historial_impulsos: dict[str, list[datetime]] = {}
        self._lock = threading.Lock()

    def registrar_impulso(self, device_id: str, timestamp: datetime | None = None) -> float:
        ts = timestamp or datetime.now(timezone.utc)
        limite = ts - timedelta(seconds=self.ventana_segundos)

        with self._lock:
            if device_id not in self._historial_impulsos:
                self._historial_impulsos[device_id] = []

            # Filtrar impulsos viejos fuera de la ventana
            recientes = [t for t in self._historial_impulsos[device_id] if t >= limite]
            recientes.append(ts)
            self._historial_impulsos[device_id] = recientes

            # Frecuencia en la ventana
            count = len(recientes)
            return float(count)

    def determinar_estado(self, ppm: float) -> str:
        if ppm >= self.umbral_marcha_ppm:
            return EstadoMaquina.MARCHA.value
        return EstadoMaquina.PARADA.value


class ControlSecuencia:
    """Cuenta los mensajes que faltaron según el `seq` del equipo. Un mensaje atrasado (datalogger) no retrocede el contador."""

    def __init__(self) -> None:
        self._ultimo: dict[str, int] = {}
        self._perdidos: defaultdict[str, int] = defaultdict(int)

    def registrar(self, dispositivo_id: str, seq: int) -> int:
        """Devuelve cuántos mensajes faltan desde el último `seq` visto de ese equipo."""
        ultimo = self._ultimo.get(dispositivo_id)
        if ultimo is not None and seq <= ultimo:
            return 0
        faltantes = 0 if ultimo is None else seq - ultimo - 1
        self._ultimo[dispositivo_id] = seq
        self._perdidos[dispositivo_id] += faltantes
        return faltantes

    def perdidos(self, dispositivo_id: str) -> int:
        return self._perdidos.get(dispositivo_id, 0)


class _Registro(NamedTuple):
    canal: int
    nivel: bool
    t_utc: datetime
    seq: int | None
    confiable: bool = True


class _Conocido(NamedTuple):
    activo: bool
    t_utc: datetime


class IngestarAutomateUseCase:
    _device_cache: ClassVar[dict[str, Dispositivo]] = {}
    _lock: ClassVar[threading.Lock] = threading.Lock()
    _conocidos: ClassVar[dict[tuple[str, int], _Conocido]] = {}
    _secuencia: ClassVar[ControlSecuencia] = ControlSecuencia()
    _calculador_compartido: ClassVar[CalculadorCadenciaProduccionService | None] = None
    _acumulados: ClassVar[dict[tuple[str, int], int]] = {}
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
        self.repo_produccion = repo_produccion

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
            cls._acumulados.clear()
            cls._cargas_por_canal.clear()

    def _obtener_o_crear_dispositivo(self, device_uid_raw: str, ahora: datetime) -> Dispositivo | None:
        uid_limpio = device_uid_raw.replace(":", "").replace("-", "").upper()

        # Ajuste a 12 caracteres hex para MacAddress si es más corto o formato custom
        if len(uid_limpio) < 12:
            uid_limpio = uid_limpio.zfill(12)
        elif len(uid_limpio) > 12:
            uid_limpio = uid_limpio[-12:]

        try:
            mac_vo = MacAddress(uid_limpio)
        except Exception:
            return None

        with self._lock:
            if mac_vo.valor in self._device_cache:
                disp = self._device_cache[mac_vo.valor]
                disp.marcar_online(ahora)
                return disp

            disp = self.repo_dispositivos.obtener_por_uid(
                mac_vo
            )  # Automate: un solo medidor por MAC (default del puerto)
            if not disp:
                if not self.permitir_auto_registro:
                    return None
                nuevo = Dispositivo(
                    id=str(uuid.uuid4()),
                    device_uid=mac_vo,
                    nombre=f"Automate-{mac_vo.valor[-4:]}",
                    modelo="Automate24V4M",
                    estado=EstadoDispositivo.ONLINE,
                    visto_por_ultima_vez=ahora,
                )
                saved = self.repo_dispositivos.guardar(nuevo)
                self._device_cache[mac_vo.valor] = saved
                return saved
            else:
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
        dispositivo = self._obtener_o_crear_dispositivo(device_uid_raw, ahora)
        if not dispositivo:
            return

        self.repo_dispositivos.actualizar_heartbeat(
            dispositivo.id,
            dispositivo.estado,
            ahora,
        )

        if subtopico == "onoff":
            self._registrar_conectividad(dispositivo.id, payload)
            return
        if subtopico == _SUBTOPICO_DATALOGGER:
            fuente: FuenteEstadoAutomate | None = FuenteEstadoAutomate.DATALOGGER
        else:
            fuente = _FUENTE_POR_SUBTOPICO.get((subtopico, subtopico_secundario))
        if fuente is None:
            return
        for registro in self._registros_ordenados(payload):
            self._procesar_registro(dispositivo, registro, fuente, ahora)

    def _registrar_conectividad(self, dispositivo_id: str, payload: Any) -> None:
        """`onoff` (LWT) solo se registra: no hay campos de estado documentados para persistir."""
        if self.logger:
            self.logger.info("automate_onoff", dispositivo_id=dispositivo_id, campos=sorted(_claves(payload)))

    def _registros_ordenados(self, payload: Any) -> list[_Registro]:
        """Lee el payload y devuelve las lecturas válidas en orden de `t`. Las inválidas se registran y se descartan."""
        items = payload if isinstance(payload, list) else [payload] if isinstance(payload, dict) else []
        seq_mensaje = payload.get("seq") if isinstance(payload, dict) else None
        registros: list[_Registro] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            canal = item.get("id")
            if not isinstance(canal, int) or not CANAL_AUTOMATE_MIN <= canal <= CANAL_AUTOMATE_MAX:
                continue  # analógicos (13 y 14) y otros puertos: no entran al flanco digital
            nivel = a_nivel(item.get("v"))
            marca = interpretar_marca_de_tiempo(item.get("t"), self.zona_automate)
            if nivel is None or marca is None:
                if self.logger:
                    self.logger.warning("automate_lectura_invalida", canal=canal, motivo="nivel_o_tiempo")
                continue
            seq = item.get("seq", seq_mensaje)
            seq_valido = seq if isinstance(seq, int) and not isinstance(seq, bool) else None
            registros.append(_Registro(canal, nivel, marca.instante, seq_valido, marca.confiable))
        return sorted(registros, key=lambda r: r.t_utc)

    def _procesar_registro(
        self, dispositivo: Dispositivo, registro: _Registro, fuente: FuenteEstadoAutomate, ahora: datetime
    ) -> None:
        self._registrar_secuencia(dispositivo.id, registro.seq)
        self._advertir_desvio(dispositivo.id, registro, ahora, fuente)

        previo = self._conocido(dispositivo.id, registro.canal)
        if previo is not None and registro.t_utc <= previo.t_utc:
            return  # repetido o atrasado: no cambia lo que ya se sabe del canal
        carga = self._carga_de_canal(dispositivo.id, registro.canal)
        # El nivel crudo se interpreta según el cableado del canal: 1 o 0 es «contacto cerrado» (issue #289).
        activo = registro.nivel == (bool(carga.nivel_activo) if carga is not None else True)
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
                        desvio_reloj=self._hay_desvio(registro, ahora, fuente),
                        hora_confiable=registro.confiable,
                    )
                )
            return
        if registro.canal == PUERTO_PRODUCCION_LEGADO and previo is not None and activo and not previo.activo:
            self._contar_impulso_legado(dispositivo, registro, fuente, ahora)

    def _registrar_secuencia(self, dispositivo_id: str, seq: int | None) -> None:
        if seq is None:
            return
        faltantes = self._secuencia.registrar(dispositivo_id, seq)
        if faltantes and self.logger:
            self.logger.warning("automate_seq_perdidos", dispositivo_id=dispositivo_id, faltantes=faltantes)

    def _advertir_desvio(
        self, dispositivo_id: str, registro: _Registro, ahora: datetime, fuente: FuenteEstadoAutomate
    ) -> None:
        if not self._hay_desvio(registro, ahora, fuente):
            return
        if self.logger:
            self.logger.warning(
                "automate_desvio_reloj", dispositivo_id=dispositivo_id, desvio_s=round(self._desvio(registro, ahora), 3)
            )

    def _hay_desvio(self, registro: _Registro, ahora: datetime, fuente: FuenteEstadoAutomate) -> bool:
        """El buffer del datalogger trae lecturas viejas a propósito: su marca no mide el desvío del reloj."""
        if fuente is FuenteEstadoAutomate.DATALOGGER:
            return False
        return self._desvio(registro, ahora) > self.desvio_maximo_s

    @staticmethod
    def _desvio(registro: _Registro, ahora: datetime) -> float:
        return abs((ahora - registro.t_utc).total_seconds())

    def _contar_impulso_legado(
        self, dispositivo: Dispositivo, registro: _Registro, fuente: FuenteEstadoAutomate, ahora: datetime
    ) -> None:
        ppm = self.calculador_cadencia.registrar_impulso(dispositivo.id, registro.t_utc)
        nuevo_estado = self.calculador_cadencia.determinar_estado(ppm)
        if self.disponibilidad_use_case:
            self._actualizar_disponibilidad_por_ppm(dispositivo.id, nuevo_estado, ppm, registro.t_utc)
        if self.repo_produccion is not None:
            self._persistir_conteo(dispositivo.id, registro, fuente, ahora)

    def _persistir_conteo(
        self, dispositivo_id: str, registro: _Registro, fuente: FuenteEstadoAutomate, ahora: datetime
    ) -> None:
        """Guarda el total acumulado hasta este flanco. Sigue el conteo a través de reinicios: el primer
        acumulado del proceso se lee de la base."""
        clave = (dispositivo_id, registro.canal)
        acumulado = self._acumulado_actual(dispositivo_id, registro.canal) + 1
        lectura = LecturaProduccionAutomate(
            dispositivo_id=dispositivo_id,
            canal=registro.canal,
            t_utc=registro.t_utc,
            acumulado=acumulado,
            fuente=fuente,
            recibido_en=ahora,
            hora_confiable=registro.confiable,
        )
        if self.repo_produccion is not None and self.repo_produccion.guardar(lectura):
            with self._lock:
                self._acumulados[clave] = acumulado
        else:
            with self._lock:
                self._acumulados.pop(clave, None)  # la fila ya existía o falló: se vuelve a leer de la base

    def _acumulado_actual(self, dispositivo_id: str, canal: int) -> int:
        clave = (dispositivo_id, canal)
        with self._lock:
            if clave in self._acumulados:
                return self._acumulados[clave]
        ultimo = self.repo_produccion.ultimo_acumulado(dispositivo_id, canal) if self.repo_produccion else None
        base = ultimo or 0
        with self._lock:
            self._acumulados[clave] = base
        return base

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
        """Actualiza la disponibilidad infiriendo nivel de actividad según impulsos recibidos.

        Nota metrológica:
        La conversión `potencia_simulada = ppm * 10.0` es una aproximación empírica:
        corresponde a 'potencia estimada por pulsos (ppm*10)' utilizada exclusivamente para
        alimentar el clasificador de disponibilidad en equipos de pulso digital Automate.
        NO constituye una medición eléctrica directa de potencia activa ni telemetría de
        medidor fiscal o analizador de redes. Nunca se aplica a un canal conectado a un contactor.
        """
        if not self.disponibilidad_use_case:
            return
        try:
            # Potencia estimada por pulsos (ppm*10), no medición eléctrica directa
            potencia_simulada = ppm * 10.0 if nuevo_estado == "MARCHA" else 0.0
            if self.logger:
                self.logger.debug(
                    "potencia_estimada_por_pulsos",
                    dispositivo_id=dispositivo_id,
                    potencia_w=potencia_simulada,
                    ppm=ppm,
                    metodo="potencia estimada por pulsos (ppm*10)",
                )
            self.disponibilidad_use_case.clasificar_lectura(
                dispositivo_id=dispositivo_id,
                potencia_w=potencia_simulada,
                recorded_at=ahora,
            )
        except Exception as e:
            if self.logger:
                self.logger.error("error_actualizar_disponibilidad_ppm", error=str(e))


def _claves(payload: Any) -> set[str]:
    if isinstance(payload, dict):
        return {str(k) for k in payload}
    if isinstance(payload, list):
        return {str(k) for item in payload if isinstance(item, dict) for k in item}
    return set()
