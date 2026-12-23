"""src/application/use_cases/asistencia/avisar_respuestas.py — Le escribe al cliente que DataMaq respondió (#325)."""

from datetime import datetime

from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.asistencia.correo_cliente import (
    ANTIGUEDAD_MAXIMA,
    ESPERA,
    CorreoClientePort,
    PoliticaCorreoCliente,
    RepositorioCorreoClientePort,
    RespuestaSinLeer,
)
from src.domain.auth.ports import RepositorioUsuariosPort
from src.domain.telemetria.ports import LoggerPort
from src.domain.telemetria.value_objects import ResultadoEnvioCorreo


class AvisarRespuestasUseCase:
    """Un correo por tanda. Con el servidor de correo caído, queda para la próxima vuelta."""

    def __init__(
        self,
        repo: RepositorioCorreoClientePort,
        usuarios: RepositorioUsuariosPort,
        acceso_plantas: GestionarAccesoPlantasUseCase,
        correo: CorreoClientePort,
        politica: PoliticaCorreoCliente,
        logger: LoggerPort,
    ) -> None:
        self._repo = repo
        self._usuarios = usuarios
        self._acceso_plantas = acceso_plantas
        self._correo = correo
        self._politica = politica
        self._logger = logger

    def ejecutar(self, ahora: datetime, limite: int) -> None:
        if not self._politica.encendida:
            return
        for respuesta in self._repo.por_avisar(ahora - ANTIGUEDAD_MAXIMA, ahora - ESPERA, limite):
            destino = self._destino(respuesta)
            if destino is not None:
                resultado = self._correo.avisar(*destino, respuesta.caso_id)
                if resultado is ResultadoEnvioCorreo.SIN_SERVIDOR:
                    return
                if resultado is not ResultadoEnvioCorreo.ENVIADO:
                    # Rechazaron ese mensaje, no el servidor: repetirlo cada 30 s no lo arregla. Queda sin leer en la app.
                    self._logger.warning("asistencia_correo_rechazado", caso_id=respuesta.caso_id)
            self._repo.marcar_avisada(respuesta)

    def _destino(self, respuesta: RespuestaSinLeer) -> tuple[str, str] | None:
        """Dirección y planta. `None` si el usuario ya no puede ver el caso o no hay que escribirle."""
        usuario = self._usuarios.obtener_por_id(respuesta.usuario_id)
        if usuario is None or not usuario.esta_activo or usuario.rol == "superadmin" or "@" not in usuario.usuario:
            return None
        if not self._politica.permite(usuario.usuario):
            return None
        plantas = self._acceso_plantas.resolver(usuario.id, usuario.rol, usuario.organizacion_id)
        planta = next((p.nombre for p in plantas if p.id == respuesta.planta_id), None)
        return (usuario.usuario, planta) if planta is not None else None
