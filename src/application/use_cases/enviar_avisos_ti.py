"""src/application/use_cases/enviar_avisos_ti.py — Correo interno de alarmas de TI, uno por equipo (#327)."""

from collections import defaultdict
from datetime import datetime, timedelta

from src.domain.telemetria.entities import AlertaDispositivo
from src.domain.telemetria.ports import LoggerPort, RepositorioDispositivosPort
from src.domain.telemetria.ports_avisos import CorreoAlarmasTIPort, RepositorioAvisosTIPort
from src.domain.telemetria.servicios.episodios_ti import episodios_vigentes, hay_que_avisar
from src.domain.telemetria.value_objects import ResultadoEnvioCorreo

# Alcanza para contar desde cuándo dura un episodio con rebotes sin releer toda la historia.
HISTORIA = timedelta(days=30)


class EnviarAvisosTI:
    """Lo que no sale queda para la próxima vuelta del monitor."""

    def __init__(
        self,
        repo: RepositorioAvisosTIPort,
        dispositivos: RepositorioDispositivosPort,
        correo: CorreoAlarmasTIPort,
        logger: LoggerPort,
    ) -> None:
        self._repo = repo
        self._dispositivos = dispositivos
        self._correo = correo
        self._logger = logger

    def ejecutar(self, ahora: datetime) -> None:
        por_equipo: defaultdict[str, list[AlertaDispositivo]] = defaultdict(list)
        for alerta in self._repo.alarmas(ahora - HISTORIA):
            por_equipo[alerta.dispositivo_id].append(alerta)
        if not por_equipo:
            return
        enviados = self._repo.enviados(ahora - HISTORIA)
        for equipo in self._dispositivos.listar():
            episodios = episodios_vigentes(por_equipo.get(equipo.id, []), ahora)
            if not equipo.esta_activo or not hay_que_avisar(episodios, enviados.get(equipo.id, []), ahora):
                continue
            resultado = self._correo.enviar(equipo, episodios)
            if resultado is ResultadoEnvioCorreo.ENVIADO:
                self._repo.registrar_envio(equipo.id, [e.tipo for e in episodios], ahora)
                continue
            self._logger.warning("aviso_ti_pendiente", dispositivo_id=equipo.id, motivo=resultado.value)
            if resultado is ResultadoEnvioCorreo.SIN_SERVIDOR:
                return
