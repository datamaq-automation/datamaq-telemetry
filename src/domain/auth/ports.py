"""src/domain/auth/ports.py."""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

from src.domain.auth.entities import (
    AccesoPlantaUsuario,
    DispositivoConfiable,
    TokenAccesoPersonal,
    UsuarioAuth,
    ValidacionCambioContrasena,
)


class RepositorioUsuariosPort(ABC):
    @abstractmethod
    def obtener_por_usuario(self, usuario: str) -> UsuarioAuth | None:
        pass

    def obtener_por_id(self, usuario_id: str) -> UsuarioAuth | None:
        return None

    @abstractmethod
    def guardar(self, usuario: UsuarioAuth) -> UsuarioAuth:
        pass


class RepositorioAccesosPlantaPort(ABC):
    """Asignación explícita usuario ↔ planta (`user_facility_access`).

    Sin filas para un usuario, la política de dominio cae al comportamiento
    histórico: todas las plantas de su organización, con permiso de cambio.
    """

    @abstractmethod
    def listar_por_usuario(self, usuario_id: str) -> list[AccesoPlantaUsuario]:
        pass

    @abstractmethod
    def reemplazar(self, usuario_id: str, accesos: list[AccesoPlantaUsuario]) -> list[AccesoPlantaUsuario]:
        """Sustituye el conjunto completo de accesos del usuario (idempotente)."""
        pass


class GeneradorTokenPort(ABC):
    @abstractmethod
    def generar(
        self,
        usuario_id: str,
        usuario: str,
        expira_en: datetime,
        rol: str = "operador",
        organizacion_id: str | None = None,
        scope: str | None = None,
        client_id: str | None = None,
    ) -> str:
        pass

    @abstractmethod
    def verificar(self, token: str) -> dict[str, Any] | None:
        pass

    @abstractmethod
    def generar_mfa(self, usuario_id: str, usuario: str, expira_en: datetime) -> str:
        pass

    @abstractmethod
    def verificar_mfa(self, token: str) -> dict[str, Any] | None:
        pass

    def generar_recuperacion(self, usuario_id: str, usuario: str, expira_en: datetime, hash_actual: str) -> str:
        return ""

    def verificar_recuperacion(self, token: str) -> dict[str, Any] | None:
        return None


class ServicioTOTPPort(ABC):
    @abstractmethod
    def generar_secreto(self) -> str:
        pass

    @abstractmethod
    def verificar_codigo(self, secreto: str, codigo: str) -> bool:
        pass

    @abstractmethod
    def verificar_codigo_con_ventana(
        self, secreto: str, codigo: str, ventana_valida: int = 1
    ) -> tuple[bool, int | None]:
        """Verifica el código TOTP y devuelve si es válido junto con el índice de ventana temporal (timecode)."""
        pass

    @abstractmethod
    def generar_uri(self, usuario: str, secreto: str, emisor: str = "DataMaq") -> str:
        pass

    @abstractmethod
    def generar_qr_svg(self, uri: str) -> str:
        pass


class CifradorSecreto2FAPort(ABC):
    @abstractmethod
    def cifrar(self, texto_plano: str) -> str:
        pass

    @abstractmethod
    def descifrar(self, texto_cifrado: str) -> str:
        pass


class ServicioEmailPort(ABC):
    @abstractmethod
    def enviar_email_recuperacion(self, destinatario: str, enlace_restablecimiento: str) -> bool:
        pass

    @abstractmethod
    def enviar_codigo_cambio_contrasena(self, destinatario: str, codigo: str) -> bool:
        """Envía el OTP de 4 dígitos. El código nunca debe quedar en logs."""

    @abstractmethod
    def notificar_cambio_contrasena(self, destinatario: str, momento: datetime, ip: str | None) -> bool:
        """Confirma que la contraseña cambió. No incluye la contraseña ni el código."""


class RepositorioDispositivosConfiablesPort(ABC):
    @abstractmethod
    def obtener_por_hash(self, token_hash: str) -> DispositivoConfiable | None:
        pass

    @abstractmethod
    def guardar(self, dispositivo: DispositivoConfiable) -> DispositivoConfiable:
        pass

    @abstractmethod
    def actualizar_acceso(self, id: str, ip: str, ultimo_acceso: datetime) -> None:
        pass

    @abstractmethod
    def revocar_todos_de_usuario(self, usuario_id: str) -> int:
        pass


class RepositorioCambioContrasenaPort(ABC):
    """Validaciones OTP de cambio de contraseña y su auditoría propia."""

    @abstractmethod
    def crear_validacion(
        self, usuario_id: str, codigo_hash: str, ttl_expira: datetime, ahora: datetime
    ) -> ValidacionCambioContrasena:
        pass

    @abstractmethod
    def invalidar_vigentes(self, usuario_id: str, ahora: datetime) -> None:
        pass

    @abstractmethod
    def contar_solicitudes_desde(self, usuario_id: str, desde: datetime) -> int:
        pass

    @abstractmethod
    def contar_auditoria_desde(self, usuario_id: str, estado: str, desde: datetime) -> int:
        """Cuenta eventos de auditoría de cambio de contraseña del usuario con ese estado desde `desde`."""

    @abstractmethod
    def obtener_vigente(self, usuario_id: str, ahora: datetime) -> ValidacionCambioContrasena | None:
        pass

    @abstractmethod
    def registrar_intento_fallido(self, validacion_id: int) -> int:
        """Incrementa intentos_fallidos y devuelve el total nuevo."""

    @abstractmethod
    def consumir(self, validacion_id: int, ahora: datetime) -> None:
        pass

    @abstractmethod
    def aplicar_cambio(
        self,
        validacion_id: int,
        usuario_id: str,
        hash_contrasena: str,
        ip: str | None,
        user_agent: str | None,
        ahora: datetime,
    ) -> bool:
        """Usa el código, guarda la contraseña, cierra las sesiones y audita: todo o nada.

        Devuelve False, sin cambiar nada, si el código ya se había usado.
        """

    @abstractmethod
    def registrar_auditoria(
        self, usuario_id: str, estado: str, ip: str | None, user_agent: str | None, ahora: datetime
    ) -> None:
        pass


class RepositorioTokensMcpPort(ABC):
    """Puerto de persistencia para Tokens de Acceso Personal (PAT) de MCP."""

    @abstractmethod
    def guardar(self, token: TokenAccesoPersonal) -> TokenAccesoPersonal:
        """Persiste un nuevo token PAT."""
        pass

    @abstractmethod
    def obtener_por_id(self, token_id: str) -> TokenAccesoPersonal | None:
        """Obtiene un token por su identificador único."""
        pass

    @abstractmethod
    def buscar_por_prefijo_y_hash(self, prefijo: str, token_hash: str) -> TokenAccesoPersonal | None:
        """Busca un token activo por prefijo indexado y verificación de hash."""
        pass

    @abstractmethod
    def listar_por_usuario(self, usuario_id: str) -> list[TokenAccesoPersonal]:
        """Lista todos los tokens activos (no revocados) del usuario."""
        pass

    @abstractmethod
    def actualizar(self, token: TokenAccesoPersonal) -> TokenAccesoPersonal:
        """Actualiza el estado de un token existente (ej. revocación o último uso)."""
        pass
