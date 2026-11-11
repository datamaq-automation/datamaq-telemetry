"""src/application/use_cases/monitorear_potencia_y_alarma.py."""

import logging
from datetime import datetime, timedelta, timezone
from typing import ClassVar

from src.application.dtos.notificador_dto import NotificadorEstadoDTO
from src.domain.notificaciones.entities import ActuadorIoT, EstadoActuador
from src.domain.notificaciones.ports import (
    PublicadorAlarmaPort,
    RepositorioActuadoresPort,
)
from src.domain.notificaciones.servicios.monitor_potencia_tuya import (
    MonitorPotenciaTuyaService,
)
from src.domain.telemetria.entities import LogEstadoDispositivo
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.ports import (
    BufferTelemetriaEnVivoPort,
    RepositorioOrganizacionesPort,
    RepositorioTelemetriaPort,
)
from src.domain.telemetria.servicios.arbol_unifilar import ArbolUnifilarService
from src.domain.telemetria.value_objects import TipoNodoUnifilar

logger = logging.getLogger(__name__)


def _buscar_disparo_en_actuadores(
    repo_actuadores: RepositorioActuadoresPort,
    planta_id: str,
    inicio_bloque_actual: datetime,
) -> bool:
    """Retorna True si algún actuador ya fue comandado dentro del bloque actual."""
    try:
        for act in repo_actuadores.listar_por_alerta(
            planta_id=planta_id,
            tipo_alerta="EXCESO_POTENCIA_CONTRATADA",
        ):
            if isinstance(act.ultimo_comando_en, datetime):
                ts_cmd = (
                    act.ultimo_comando_en
                    if act.ultimo_comando_en.tzinfo is not None
                    else act.ultimo_comando_en.replace(tzinfo=timezone.utc)
                )
                if ts_cmd >= inicio_bloque_actual:
                    return True
    except Exception as e:
        logger.debug(f"Error inicializando estado de bloque para actuadores: {e}")
    return False


async def _despachar_comandos_actuadores(
    publisher: PublicadorAlarmaPort,
    repo_actuadores: RepositorioActuadoresPort | None,
    planta_id: str,
    alarma_nueva: bool,
    ahora: datetime,
) -> int:
    """Envía comandos MQTT a los actuadores configurados para la planta."""
    actuadores: list[ActuadorIoT] = []
    if repo_actuadores:
        try:
            actuadores = repo_actuadores.listar_por_alerta(
                planta_id=planta_id,
                tipo_alerta="EXCESO_POTENCIA_CONTRATADA",
            )
        except Exception as e:
            logger.error(f"Error consultando actuadores para planta {planta_id}: {e}")

    if actuadores:
        for act in actuadores:
            if not alarma_nueva and not act.rearme_automatico:
                continue
            accion = "ACTIVAR" if alarma_nueva else "DESACTIVAR"
            await publisher.publicar_comando_actuador(
                actuador=act,
                accion=accion,
                duracion_segundos=act.duracion_pulso_segundos,
            )
            act.estado = EstadoActuador.ON if alarma_nueva else EstadoActuador.OFF
            act.ultimo_comando_en = ahora
            if repo_actuadores:
                try:
                    repo_actuadores.guardar(act)
                except Exception as e:
                    logger.warning(f"Error actualizando estado actuador {act.id}: {e}")
    else:
        await publisher.publicar_alarma_sonora(alarma_nueva)

    return len(actuadores)


def _guardar_log_disparo(
    repo_telemetria: RepositorioTelemetriaPort,
    dispositivo_id: str,
    planta_id: str,
    potencia_promedio_w: float,
    ahora: datetime,
) -> None:
    """Registra en auditoría telemetría el disparo de alarma por exceso de potencia."""
    log_estado = LogEstadoDispositivo(
        id=None,
        dispositivo_id=dispositivo_id,
        registrado_en=ahora,
        payload_bruto={
            "estado": "ALARMA_DISPARADA",
            "motivo": "EXCESO_POTENCIA_PROYECTADA",
            "potencia_promedio": float(potencia_promedio_w),
            "planta_id": planta_id,
        },
    )
    try:
        repo_telemetria.guardar_log_estado(log_estado)
    except Exception as e:
        logger.error(f"Fallo al guardar status_log de alarma: {e}")


def _consultar_promedios_sql(
    repo: RepositorioTelemetriaPort,
    medidores: list[str],
    inicio_bloque_actual: datetime,
    ahora: datetime,
    calcular_anterior: bool,
) -> tuple[float | None, float | None]:
    """Obtiene promedios bucketizados de potencia actual y anterior desde SQL."""
    prom_ant = None
    if calcular_anterior:
        inicio_bloque_anterior = inicio_bloque_actual - timedelta(minutes=15)
        vals_ant = repo.obtener_potencia_bucketizada_sql(
            device_ids=medidores,
            desde=inicio_bloque_anterior,
            hasta=inicio_bloque_actual,
            bucket_segundos=900,
        )
        prom_ant = sum(vals_ant) if vals_ant else 0.0

    vals_act = repo.obtener_potencia_bucketizada_sql(
        device_ids=medidores,
        desde=inicio_bloque_actual,
        hasta=ahora,
        bucket_segundos=900,
    )
    prom_act = sum(vals_act) if vals_act else None
    return prom_act, prom_ant


class MonitorearPotenciaYAlarmaUseCase:
    """Monitorea potencia en vivo y controla alarma del GF-SMBOX-PLUS y actuadores IoT asignados.

    Orquesta: lectura de potencia actual, evaluación de umbral multi-planta, publicación MQTT.
    """

    _estados_alarma_planta: ClassVar[dict[str, bool]] = {}
    _ultimo_bloque_evaluado: ClassVar[dict[str, datetime]] = {}
    _ultimo_bloque_disparado: ClassVar[dict[str, datetime]] = {}
    _ultimos_promedios_bloque_anterior_w: ClassVar[dict[str, float]] = {}
    _bloques_anteriores_calculados: ClassVar[dict[str, datetime]] = {}
    _estado_alarma_anterior: ClassVar[bool] = False

    def __init__(
        self,
        repo_organizaciones: RepositorioOrganizacionesPort,
        buffer_telemetria: BufferTelemetriaEnVivoPort,
        publisher: PublicadorAlarmaPort | None = None,
        repo_telemetria: RepositorioTelemetriaPort | None = None,
        repo_actuadores: RepositorioActuadoresPort | None = None,
        evaluar_cualquier_minuto: bool = False,
    ) -> None:
        self._repo_org = repo_organizaciones
        self._buffer = buffer_telemetria
        self._publisher = publisher
        self._repo_telemetria = repo_telemetria
        self._repo_actuadores = repo_actuadores
        self._evaluar_cualquier_minuto = evaluar_cualquier_minuto
        self._servicio = MonitorPotenciaTuyaService()
        self.__dict__["_estado_alarma_anterior"] = False

    async def ejecutar(self, planta_id: str) -> NotificadorEstadoDTO:
        """Evalúa la alarma y publica comando si hay cambio de estado."""
        planta = self._repo_org.obtener_planta_por_id(planta_id)
        if not planta:
            raise PlantaNoEncontradaError(f"Planta {planta_id} no encontrada.")

        potencia_contratada_w = self._obtener_potencia_contratada(planta_id)
        potencia_adquirida_w = self._obtener_potencia_adquirida_viva(planta_id)
        if potencia_adquirida_w is None:
            logger.warning(f"No hay datos de potencia disponibles para planta {planta_id}")
            potencia_adquirida_w = 0.0

        if self._repo_telemetria is None:
            return await self._ejecutar_legacy(planta_id, potencia_contratada_w, potencia_adquirida_w)

        return await self._ejecutar_cuartohorario(planta_id, potencia_contratada_w, potencia_adquirida_w)

    async def _ejecutar_legacy(
        self,
        planta_id: str,
        potencia_contratada_w: float,
        potencia_adquirida_w: float,
    ) -> NotificadorEstadoDTO:
        resultado = self._servicio.evaluar_alarma(
            potencia_adquirida_w=potencia_adquirida_w,
            potencia_contratada_w=potencia_contratada_w,
            alarma_sonora_activa=self._estado_alarma_anterior,
        )
        alarma_nueva = bool(resultado["alarma_activar"])
        alarma_activa = alarma_nueva if self._publisher is None else self._estado_alarma_anterior

        if self._publisher is not None and alarma_nueva != self._estado_alarma_anterior:
            if await self._publisher.publicar_alarma_sonora(alarma_nueva):
                self.__dict__["_estado_alarma_anterior"] = alarma_nueva
                self.__class__._estado_alarma_anterior = alarma_nueva
                alarma_activa = alarma_nueva
                logger.info(
                    f"Alarma {'activada' if alarma_nueva else 'desactivada'} ({resultado['porcentaje_uso']:.1f}%)"
                )
            else:
                logger.error("Fallo al publicar comando de alarma")

        return NotificadorEstadoDTO(
            alarmaActiva=alarma_activa,
            potenciaAdquiridaW=potencia_adquirida_w,
            potenciaContratadaW=potencia_contratada_w,
            porcentajeUso=resultado["porcentaje_uso"],
            ultimoEvento=datetime.now(timezone.utc),
        )

    def _inicializar_estado_bloque(self, planta_id: str, inicio_bloque_actual: datetime) -> None:
        """Inicializa y sincroniza el estado de bloque cuartohorario para una planta."""
        bloque_previo = self.__class__._ultimo_bloque_evaluado.get(planta_id)
        if bloque_previo is not None and bloque_previo != inicio_bloque_actual:
            self.__class__._estados_alarma_planta[planta_id] = False
            self.__class__._ultimo_bloque_disparado.pop(planta_id, None)
        self.__class__._ultimo_bloque_evaluado[planta_id] = inicio_bloque_actual

        if (
            planta_id not in self.__class__._estados_alarma_planta
            and self._repo_actuadores
            and _buscar_disparo_en_actuadores(self._repo_actuadores, planta_id, inicio_bloque_actual)
        ):
            self.__class__._estados_alarma_planta[planta_id] = True
            self.__class__._ultimo_bloque_disparado[planta_id] = inicio_bloque_actual

    async def _ejecutar_cuartohorario(
        self,
        planta_id: str,
        potencia_contratada_w: float,
        potencia_adquirida_w: float,
    ) -> NotificadorEstadoDTO:
        ahora = datetime.now(timezone.utc)
        inicio_bloque_actual = ahora.replace(minute=(ahora.minute // 15) * 15, second=0, microsecond=0)
        minuto_actual = ahora.minute % 15

        self._inicializar_estado_bloque(planta_id, inicio_bloque_actual)

        medidores = self._obtener_medidores_frontera(planta_id)
        pot_bloque_w, pot_ant_w = self._calcular_promedios_bloques(
            planta_id=planta_id,
            medidores=medidores,
            ahora=ahora,
            potencia_viva_fallback_w=potencia_adquirida_w,
        )

        estado_anterior = self.__class__._estados_alarma_planta.get(planta_id, False)
        if not estado_anterior and self.__class__._ultimo_bloque_disparado.get(planta_id) == inicio_bloque_actual:
            self.__class__._ultimo_bloque_disparado.pop(planta_id, None)

        eval_res = self._servicio.evaluar_alarma(
            minuto_actual=minuto_actual,
            potencia_promedio_bloque_w=pot_bloque_w,
            potencia_promedio_anterior_w=pot_ant_w,
            potencia_contratada_w=potencia_contratada_w,
            alarma_sonora_activa=estado_anterior,
            evaluar_cualquier_minuto=self._evaluar_cualquier_minuto,
        )
        alarma_nueva = bool(eval_res["alarma_activar"])
        penalidad_aplicada = bool(eval_res["penalidad_aplicada"])

        ya_disparo = self.__class__._ultimo_bloque_disparado.get(planta_id) == inicio_bloque_actual and estado_anterior
        flanco_asc = (
            alarma_nueva
            and not estado_anterior
            and self.__class__._ultimo_bloque_disparado.get(planta_id) != inicio_bloque_actual
        )
        flanco_desc = not alarma_nueva and estado_anterior and not ya_disparo

        if (flanco_asc or flanco_desc) and self._publisher is not None:
            await self._publicar_cambio_alarma(
                planta_id=planta_id,
                alarma_nueva=alarma_nueva,
                minuto_actual=minuto_actual,
                potencia_promedio_bloque_w=pot_bloque_w,
                medidores=medidores,
                ahora=ahora,
            )

        estado_actual = (
            alarma_nueva
            if self._publisher is None
            else self.__class__._estados_alarma_planta.get(planta_id, alarma_nueva)
        )

        return NotificadorEstadoDTO(
            alarmaActiva=estado_actual,
            potenciaAdquiridaW=potencia_adquirida_w,
            potenciaContratadaW=potencia_contratada_w,
            porcentajeUso=eval_res["porcentaje_uso"],
            ultimoEvento=ahora,
            minutoActualBloque=minuto_actual,
            penalidadAplicada=penalidad_aplicada,
        )

    def _calcular_promedios_bloques(
        self,
        planta_id: str,
        medidores: list[str],
        ahora: datetime,
        potencia_viva_fallback_w: float = 0.0,
    ) -> tuple[float, float]:
        """Calcula la potencia promedio del bloque actual y del bloque anterior desde SQL para la planta."""
        inicio_bloque_actual = ahora.replace(minute=(ahora.minute // 15) * 15, second=0, microsecond=0)
        pot_ant_w = self.__class__._ultimos_promedios_bloque_anterior_w.get(planta_id, 0.0)

        repo = self._repo_telemetria
        if not medidores or repo is None:
            return potencia_viva_fallback_w, pot_ant_w

        calc_ant = self.__class__._bloques_anteriores_calculados.get(planta_id) != inicio_bloque_actual
        prom_act, prom_ant = _consultar_promedios_sql(repo, medidores, inicio_bloque_actual, ahora, calc_ant)
        if prom_ant is not None:
            pot_ant_w = prom_ant
            self.__class__._ultimos_promedios_bloque_anterior_w[planta_id] = pot_ant_w
            self.__class__._bloques_anteriores_calculados[planta_id] = inicio_bloque_actual

        pot_bloque_w = prom_act if prom_act is not None else potencia_viva_fallback_w
        return pot_bloque_w, pot_ant_w

    async def _publicar_cambio_alarma(
        self,
        planta_id: str,
        alarma_nueva: bool,
        minuto_actual: int,
        potencia_promedio_bloque_w: float,
        medidores: list[str],
        ahora: datetime,
    ) -> None:
        """Publica el comando a los actuadores vinculados a la planta y alerta."""
        publisher = self._publisher
        if publisher is None:
            return

        cant = await _despachar_comandos_actuadores(
            publisher=publisher,
            repo_actuadores=self._repo_actuadores,
            planta_id=planta_id,
            alarma_nueva=alarma_nueva,
            ahora=ahora,
        )

        self.__class__._estados_alarma_planta[planta_id] = alarma_nueva
        self.__class__._estado_alarma_anterior = alarma_nueva
        self.__dict__["_estado_alarma_anterior"] = alarma_nueva
        if alarma_nueva:
            inicio_bloque_actual = ahora.replace(minute=(ahora.minute // 15) * 15, second=0, microsecond=0)
            self.__class__._ultimo_bloque_disparado[planta_id] = inicio_bloque_actual

        logger.info(
            f"Alarma {'activada' if alarma_nueva else 'desactivada'} para planta {planta_id} "
            f"(min={minuto_actual}, prom={potencia_promedio_bloque_w:.1f}W, actuadores={cant})"
        )

        repo = self._repo_telemetria
        if alarma_nueva and medidores and repo:
            _guardar_log_disparo(
                repo_telemetria=repo,
                dispositivo_id=medidores[0],
                planta_id=planta_id,
                potencia_promedio_w=potencia_promedio_bloque_w,
                ahora=ahora,
            )

    def _obtener_potencia_contratada(self, planta_id: str) -> float:
        """Obtiene la potencia contratada punta de la última factura disponible."""
        try:
            facturas = [f for f in self._repo_org.obtener_facturas_planta(planta_id) if f.tipo_dato == "potencia"]
            if not facturas:
                logger.warning(f"No hay facturas de potencia para planta {planta_id}")
                return 0.0

            factura = facturas[0]
            potencia_kw = factura.potencia_contratada_punta_kw or factura.potencia_contratada_fuera_punta_kw or 0.0
            return potencia_kw * 1000
        except Exception as e:
            logger.error(f"Error al obtener potencia contratada: {e}")
            return 0.0

    def _obtener_medidores_frontera(self, planta_id: str) -> list[str]:
        nodos = self._repo_org.obtener_nodos_unifilar(planta_id)
        if not nodos:
            return []

        arbol = ArbolUnifilarService.desde(nodos)
        nodo_raiz = next(
            (n for n in nodos if n.tipo in (TipoNodoUnifilar.TGBT, TipoNodoUnifilar.TRANSFORMADOR)),
            None,
        ) or next((n for n in nodos if n.parent_id is None), None)

        if not nodo_raiz:
            return []

        return arbol.medidores_frontera(nodo_raiz.id)

    def _obtener_potencia_adquirida_viva(self, planta_id: str) -> float | None:
        """Obtiene la potencia activa instantánea en vivo de los medidores frontera."""
        try:
            medidores = self._obtener_medidores_frontera(planta_id)
            if not medidores:
                return None

            potencia_total = 0.0
            for device_id in medidores:
                datos = self._buffer.obtener(device_id)
                if datos:
                    ultimo = datos[-1]
                    valor = ultimo.get("potencia_activa_total_W")
                    if valor is None:
                        valor = ultimo.get("potencia_activa_total_w")
                    if valor is not None:
                        potencia_total += float(valor)

            return potencia_total if potencia_total > 0 else None

        except Exception as e:
            logger.error(f"Error al obtener potencia en vivo: {e}")
            return None
