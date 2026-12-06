"""src/infrastructure/security/logging_filter.py — Filtro de sanitización determinístico (#348, SGSI-3).

Implementa control ISO/IEC 27001:2022 A.8.15 (Logging) y A.8.28 (Secure Coding)
para prevenir fugas de credenciales, tokens y datos sensibles en logs.
"""

from __future__ import annotations

import logging
import re
from typing import Any

# Patrones compilados de alta velocidad (<0.1ms por registro)
_PATRONES_SECRETOS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Tokens Bearer
    (
        re.compile(r"(?i)\b(bearer)\s+[a-zA-Z0-9\-_.~+/]+=*"),
        r"\1 [REDACTED]",
    ),
    # Tokens JWT canónicos (tres segmentos base64 separados por punto)
    (
        re.compile(r"\beyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\b"),
        r"[JWT_REDACTED]",
    ),
    # Claves clave=valor o clave: valor (password, secret, token, api_key, etc.)
    (
        re.compile(
            r'(?i)(["\']?(?:password|passwd|contrase[nñ]a|secret|token|api[_-]?key|access[_-]?token|refresh[_-]?token|otp|private[_-]?key)["\']?\s*[:=]\s*["\']?)([^"\'\s,;&]+)(["\']?)'
        ),
        r"\1***\3",
    ),
    # URLs con usuario y contraseña (ej. mysql+pymysql://user:pass@host:3306/db)
    (
        re.compile(r"([a-zA-Z0-9+_-]+://[^:]+:)([^@/]+)(@)"),
        r"\1***\3",
    ),
    # MySQL cita el valor repetido en el error de clave única (correo, token): se conserva solo la clave
    (
        re.compile(r"(Duplicate entry ')(.*?)(' for key)"),
        r"\1***\3",
    ),
    # CUIT/CUIL con formato (ej. 20-12345678-9) -> enmascara dígitos centrales
    (
        re.compile(r"\b(20|23|24|27|30|33|34)-(\d{2})\d{4}(\d{2})-(\d)\b"),
        r"\1-\2****\3-\4",
    ),
)

_CLAVES_SENSIBLES: frozenset[str] = frozenset(
    {
        "password",
        "passwd",
        "contraseña",
        "contrasena",
        "secret",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "apikey",
        "private_key",
        "otp",
        "authorization",
    }
)


def sanitizar_texto(texto: str) -> str:
    """Aplica expresiones regulares determinísticas para enmascarar datos sensibles."""
    for patron, reemplazo in _PATRONES_SECRETOS:
        texto = patron.sub(reemplazo, texto)
    return texto


def sanitizar_objeto(obj: Any, vistos: set[int] | None = None) -> Any:
    """Sanitiza de forma recursiva estructuras de datos (diccionarios, listas, tuplas)."""
    if vistos is None:
        vistos = set()

    obj_id = id(obj)
    if obj_id in vistos:
        return "[CIRCULAR]"

    if isinstance(obj, str):
        return sanitizar_texto(obj)

    if isinstance(obj, dict):
        vistos.add(obj_id)
        nuevo_dict: dict[Any, Any] = {}
        for k, v in obj.items():
            k_str = str(k).lower().replace("-", "_")
            if k_str in _CLAVES_SENSIBLES or any(s in k_str for s in ("password", "secret", "token")):
                nuevo_dict[k] = "***"
            else:
                nuevo_dict[k] = sanitizar_objeto(v, vistos)
        vistos.remove(obj_id)
        return nuevo_dict

    if isinstance(obj, list):
        vistos.add(obj_id)
        res_list = [sanitizar_objeto(elem, vistos) for elem in obj]
        vistos.remove(obj_id)
        return res_list

    if isinstance(obj, tuple):
        vistos.add(obj_id)
        res_tuple = tuple(sanitizar_objeto(elem, vistos) for elem in obj)
        vistos.remove(obj_id)
        return res_tuple

    return obj


class SanitizingLoggingFilter(logging.Filter):
    """Filtro de logging conforme a ISO/IEC 27001 A.8.15 / A.8.28.

    Intercepta LogRecord y sanitiza el mensaje principal, argumentos y diccionario de contexto.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        # Sanitizar mensaje principal si es string
        if isinstance(record.msg, str):
            record.msg = sanitizar_texto(record.msg)
        elif isinstance(record.msg, (dict, list, tuple)):
            record.msg = sanitizar_objeto(record.msg)

        # Sanitizar argumentos de interpolación
        if record.args:
            if isinstance(record.args, dict):
                record.args = sanitizar_objeto(record.args)
            elif isinstance(record.args, (tuple, list)):
                record.args = sanitizar_objeto(record.args)

        # Sanitizar campos adicionales inyectados en record
        for clave, valor in record.__dict__.items():
            if clave not in (
                "name",
                "msg",
                "args",
                "levelname",
                "levelno",
                "pathname",
                "filename",
                "module",
                "exc_info",
                "exc_text",
                "stack_info",
                "lineno",
                "funcName",
                "created",
                "msecs",
                "relativeCreated",
                "thread",
                "threadName",
                "processName",
                "process",
                "taskName",
            ):
                if isinstance(valor, (str, dict, list, tuple)):
                    record.__dict__[clave] = sanitizar_objeto(valor)

        return True
