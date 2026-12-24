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
    CanalAutomateYaAsignadoError,
    CargaNoEncontradaError,
    DominioCargasException,
    FirmaCargaInvalidaError,
    FirmaNoConfirmableError,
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
    HitoPlanAccionNoEncontradoError,
    PlanAccionNoEncontradoError,
    RolNoAutorizadoParaPrevisualizacionError,
)
from src.domain.telemetria.exceptions import (
    AlertaNoEncontradaError,
    CalibracionNoPermitidaError,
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

_ERRORES_CAMBIO_CONTRASENA: dict[type[Exception], tuple[int, dict[str, str]]] = {
    CodigoCambioInvalidoError: (400, {"error": "ValidationError", "mensaje": "codigo_invalido_o_expirado"}),
    NoSePudoEnviarCodigoError: (503, {"error": "ServiceUnavailable", "mensaje": "envio_codigo_no_disponible"}),
}

# El OCR es un problema del entorno, no del documento: mensajes estables que no exponen detalles internos.
_ERRORES_OCR: dict[type[Exception], tuple[int, dict[str, str]]] = {
    OcrNoDisponibleError: (503, {"error": "ServiceUnavailable", "mensaje": "ocr_no_disponible"}),
    OcrTiempoExcedidoError: (504, {"error": "GatewayTimeout", "mensaje": "ocr_tiempo_excedido"}),
}

_ERRORES_POR_TIPO = {**_ERRORES_CAMBIO_CONTRASENA, **_ERRORES_OCR}

_TIPOS_NOT_FOUND = (
    DispositivoNoEncontradoError,
    AlertaNoEncontradaError,
    PlantaNoEncontradaError,
    MaquinaNoEncontradaError,
    EventoDisponibilidadNoEncontradoError,
    CargaNoEncontradaError,
    CampanaNoEncontradaError,
    IntervaloActividadNoEncontradoError,
    ArticuloSgeNoEncontradoError,
    HitoPlanAccionNoEncontradoError,
    NodoUnifilarNoEncontradoError,
    PlanAccionNoEncontradoError,
    UsuarioNoEncontradoError,
)


class ErrorPresenter:
    """Presenter agnóstico de transporte para mapear excepciones a estructuras de error y códigos HTTP."""

    @staticmethod
    def presentar_excepcion(exc: Exception) -> tuple[int, dict[str, Any]]:
        if isinstance(exc, _TIPOS_NOT_FOUND):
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
                CalibracionNoPermitidaError,
            ),
        ):
            return 403, {"error": "Forbidden", "mensaje": exc.mensaje}
        elif isinstance(exc, (FirmaNoConfirmableError, CanalAutomateYaAsignadoError)):
            return 409, {"error": "Conflict", "mensaje": exc.mensaje}
        elif isinstance(exc, CapacitacionYaRegistradaError):
            return 409, {"error": "Conflict", "mensaje": exc.mensaje}
        elif type(exc) in _ERRORES_POR_TIPO:  # antes de la rama genérica de dominio, que respondería 422
            return _ERRORES_POR_TIPO[type(exc)]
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
        elif isinstance(exc, CredencialesInvalidasError):
            return 401, {"error": "Unauthorized", "mensaje": "credenciales_invalidas"}
        elif isinstance(exc, TokenMFAPendienteInvalidoError):
            return 401, {"error": "Unauthorized", "mensaje": "token_mfa_invalido"}
        elif isinstance(exc, Codigo2FAInvalidoError):
            return 400, {"error": "ValidationError", "mensaje": "codigo_2fa_invalido"}
        elif isinstance(exc, Setup2FAInvalidoError):
            return 400, {"error": "ValidationError", "mensaje": "setup_2fa_invalido"}
        elif isinstance(exc, TokenRecuperacionInvalidoError):
            return 400, {"error": "ValidationError", "mensaje": "token_recuperacion_invalido"}
        elif isinstance(exc, ContrasenaDebilError):
            return 400, {"error": "ValidationError", "mensaje": "contrasena_debil"}
        elif isinstance(exc, UsuarioInactivoError):
            return 403, {"error": "Forbidden", "mensaje": "usuario_inactivo"}
        elif isinstance(exc, DemasiadosIntentosError):
            return 429, {"error": "TooManyRequests", "mensaje": exc.mensaje}

        return 500, {"error": "InternalServerError", "mensaje": "Ocurrió un error interno en el servidor"}
