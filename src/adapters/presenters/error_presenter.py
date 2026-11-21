"""src/adapters/presenters/error_presenter.py."""

from typing import Any

from src.domain.auth.exceptions import (
    Codigo2FAInvalidoError,
    CodigoCambioInvalidoError,
    ContrasenaDebilError,
    CredencialesInvalidasError,
    DemasiadosIntentosError,
    NombreUsuarioInvalidoError,
    NoSePudoEnviarCodigoError,
    Setup2FAInvalidoError,
    TokenMFAPendienteInvalidoError,
    TokenRecuperacionInvalidoError,
    UsuarioInactivoError,
    UsuarioNoEncontradoError,
)
from src.domain.cargas.exceptions import (
    CampanaNoEncontradaError,
    CargaNoEncontradaError,
    DominioCargasException,
    FirmaCargaInvalidaError,
    IntervaloActividadNoEncontradoError,
)
from src.domain.disponibilidad.exceptions import (
    DominioDisponibilidadException,
    EventoDisponibilidadNoEncontradoError,
    MaquinaNoEncontradaError,
)
from src.domain.sge.exceptions import (
    ArticuloSgeNoEncontradoError,
    CapacitacionNoAutorizadaParaRolError,
    CapacitacionYaRegistradaError,
    DominioSgeException,
    RolNoAutorizadoParaPrevisualizacionError,
)
from src.domain.telemetria.exceptions import (
    AlertaNoEncontradaError,
    CampoGestionadoPorYamlError,
    DispositivoNoEncontradoError,
    DominioTelemetriaException,
    FactorPotenciaInvalidoError,
    MacAddressInvalidaError,
    NodoUnifilarNoEncontradoError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
    PlantaNoEncontradaError,
    TensionInvalidaError,
)

_ERRORES_EXACTOS: dict[type[Exception], tuple[int, dict[str, str]]] = {
    CodigoCambioInvalidoError: (400, {"error": "ValidationError", "mensaje": "codigo_invalido_o_expirado"}),
    NoSePudoEnviarCodigoError: (503, {"error": "ServiceUnavailable", "mensaje": "envio_codigo_no_disponible"}),
    Codigo2FAInvalidoError: (400, {"error": "ValidationError", "mensaje": "codigo_2fa_invalido"}),
    Setup2FAInvalidoError: (400, {"error": "ValidationError", "mensaje": "setup_2fa_invalido"}),
    TokenRecuperacionInvalidoError: (400, {"error": "ValidationError", "mensaje": "token_recuperacion_invalido"}),
    ContrasenaDebilError: (400, {"error": "ValidationError", "mensaje": "contrasena_debil"}),
    CredencialesInvalidasError: (401, {"error": "Unauthorized", "mensaje": "credenciales_invalidas"}),
    TokenMFAPendienteInvalidoError: (401, {"error": "Unauthorized", "mensaje": "token_mfa_invalido"}),
    UsuarioInactivoError: (403, {"error": "Forbidden", "mensaje": "usuario_inactivo"}),
}
_ERRORES_CAMBIO_CONTRASENA = _ERRORES_EXACTOS


class ErrorPresenter:
    """Presenter agnóstico de transporte para mapear excepciones a estructuras de error y códigos HTTP."""

    @staticmethod
    def presentar_excepcion(exc: Exception) -> tuple[int, dict[str, Any]]:
        if isinstance(
            exc,
            (
                DispositivoNoEncontradoError,
                AlertaNoEncontradaError,
                PlantaNoEncontradaError,
                MaquinaNoEncontradaError,
                EventoDisponibilidadNoEncontradoError,
                CargaNoEncontradaError,
                CampanaNoEncontradaError,
                IntervaloActividadNoEncontradoError,
                ArticuloSgeNoEncontradoError,
                NodoUnifilarNoEncontradoError,
                UsuarioNoEncontradoError,
            ),
        ):
            return 404, {"error": "NotFound", "mensaje": exc.mensaje}
        elif isinstance(
            exc,
            (
                MacAddressInvalidaError,
                TensionInvalidaError,
                FactorPotenciaInvalidoError,
                FirmaCargaInvalidaError,
            ),
        ):
            return 400, {"error": "ValidationError", "mensaje": exc.mensaje}
        elif isinstance(exc, CampoGestionadoPorYamlError):
            return 422, {"error": "GestionadoPorYaml", "mensaje": exc.mensaje}
        elif isinstance(
            exc,
            (
                RolNoAutorizadoParaPrevisualizacionError,
                CapacitacionNoAutorizadaParaRolError,
            ),
        ):
            return 403, {"error": "Forbidden", "mensaje": exc.mensaje}
        elif isinstance(exc, CapacitacionYaRegistradaError):
            return 409, {"error": "Conflict", "mensaje": exc.mensaje}
        elif isinstance(exc, OcrNoDisponibleError):
            return 503, {"error": "ServiceUnavailable", "mensaje": exc.mensaje}
        elif isinstance(exc, OcrTiempoExcedidoError):
            return 504, {"error": "GatewayTimeout", "mensaje": exc.mensaje}
        elif isinstance(
            exc,
            (
                DominioTelemetriaException,
                DominioDisponibilidadException,
                DominioCargasException,
                DominioSgeException,
            ),
        ):
            return 422, {"error": "DomainError", "mensaje": exc.mensaje}
        elif isinstance(exc, NombreUsuarioInvalidoError):
            return 422, {"error": "ValidationError", "mensaje": exc.mensaje}
        elif type(exc) in _ERRORES_EXACTOS:
            return _ERRORES_EXACTOS[type(exc)]
        elif isinstance(exc, DemasiadosIntentosError):
            return 429, {"error": "TooManyRequests", "mensaje": exc.mensaje}

        return 500, {"error": "InternalServerError", "mensaje": "Ocurrió un error interno en el servidor"}
