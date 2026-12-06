"""src/domain/auditoria/services.py — Servicios del dominio de auditoría."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from src.domain.auditoria.entities import RegistroAuditoria

HASH_GENESIS = "0" * 64


class SanitizadorAuditoriaService:
    """Garantiza diffs seguros en metadatos para cumplimiento estricto de ISO 27001 y Ley 25.326.

    PROHIBIDO registrar passwords, secretos, tokens o material criptográfico sensible.
    """

    PATRONES_SENSIBLES: frozenset[str] = frozenset(
        {
            "password",
            "contrasena",
            "contraseña",
            "password_hash",
            "hash_contrasena",
            "secret",
            "secreto",
            "totp_secret",
            "backup_codes",
            "totp_backup_codes",
            "token",
            "jwt",
            "api_key",
            "secret_key",
            "bearer",
            "access_token",
            "refresh_token",
        }
    )

    @classmethod
    def sanitizar_metadatos(cls, metadatos: dict[str, Any] | None) -> dict[str, Any] | None:
        if metadatos is None:
            return None

        resultado: dict[str, Any] = {}
        for clave, valor in metadatos.items():
            clave_normalizada = str(clave).lower().strip()
            es_sensible = any(patron in clave_normalizada for patron in cls.PATRONES_SENSIBLES)

            if es_sensible:
                resultado[clave] = "[REDACTED]"
            elif isinstance(valor, dict):
                resultado[clave] = cls.sanitizar_metadatos(valor)
            elif isinstance(valor, list):
                resultado[clave] = [cls.sanitizar_metadatos(item) if isinstance(item, dict) else item for item in valor]
            else:
                resultado[clave] = valor

        return resultado


@dataclass(frozen=True)
class ResultadoIntegridadAuditoria:
    """Resultado de la verificación criptográfica de la cadena de auditoría."""

    valido: bool
    total_verificados: int
    registros_legado: int
    errores: tuple[str, ...] = ()


class ServicioEncadenamientoAuditoria:
    """Calcula y verifica hashes SHA-256 encadenados para registros append-only (#349)."""

    @staticmethod
    def _normalizar_fecha(dt: datetime) -> str:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()

    @classmethod
    def payload_canonico(cls, evento: RegistroAuditoria) -> str:
        datos = {
            "id": evento.id,
            "registrado_en": cls._normalizar_fecha(evento.registrado_en),
            "categoria": evento.categoria,
            "accion": evento.accion,
            "resultado": evento.resultado,
            "actor_usuario_id": evento.actor_usuario_id,
            "actor_email": evento.actor_email,
            "actor_ip": evento.actor_ip,
            "actor_user_agent": evento.actor_user_agent,
            "recurso_tipo": evento.recurso_tipo,
            "recurso_id": evento.recurso_id,
            "metadatos": evento.metadatos,
        }
        return json.dumps(datos, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def calcular_hash(cls, evento: RegistroAuditoria, hash_anterior: str) -> str:
        canonico = cls.payload_canonico(evento)
        return hashlib.sha256(f"{hash_anterior}|{canonico}".encode()).hexdigest()

    @classmethod
    def verificar_cadena(cls, registros: Sequence[RegistroAuditoria]) -> ResultadoIntegridadAuditoria:
        errores: list[str] = []
        registros_legado = 0
        total_verificados = 0
        cadena_iniciada = False
        hash_esperado_anterior = HASH_GENESIS
        secuencia_previa: int | None = None

        for reg in registros:
            es_legado = reg.hash_registro is None and reg.hash_anterior is None and reg.secuencia is None
            if es_legado:
                if cadena_iniciada:
                    errores.append(f"registro_sin_hash_tras_cadena:{reg.id}")
                else:
                    registros_legado += 1
                continue

            cadena_iniciada = True
            total_verificados += 1
            if reg.hash_anterior != hash_esperado_anterior:
                errores.append(f"enlace_roto:{reg.id}")
            if reg.secuencia is not None and secuencia_previa is not None and reg.secuencia != secuencia_previa + 1:
                errores.append(f"salto_secuencia:{reg.id}")

            hash_calculado = cls.calcular_hash(reg, reg.hash_anterior or "")
            if reg.hash_registro != hash_calculado:
                errores.append(f"hash_alterado:{reg.id}")

            hash_esperado_anterior = reg.hash_registro or ""
            secuencia_previa = reg.secuencia

        return ResultadoIntegridadAuditoria(
            valido=len(errores) == 0,
            total_verificados=total_verificados,
            registros_legado=registros_legado,
            errores=tuple(errores),
        )
