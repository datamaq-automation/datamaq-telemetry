"""scripts/credenciales_equipo.py — Contraseña de la interfaz web de un medidor, sin pasarla por línea de comando.

Cada medidor tiene su propia contraseña, guardada en el gestor de contraseñas (decisión 2026-11-27, rotación gradual
de credenciales de medidores). No se acepta como argumento: quedaría en el historial del shell y en `ps`.

Orden de resolución:
1. la variable de entorno `DATAMAQ_DEVICE_PASSWORD`;
2. si no está y hay una terminal interactiva, se pide con `getpass` (sin eco).

Sin ninguna de las dos, el script termina con un código distinto de 0. La contraseña nunca se imprime ni se loguea.
"""

import argparse
import getpass
import os
import sys
from collections.abc import Callable, Mapping

VARIABLE_CONTRASENA = "DATAMAQ_DEVICE_PASSWORD"

MENSAJE_FALTA_CONTRASENA = (
    f"falta la contraseña del medidor: definí {VARIABLE_CONTRASENA} "
    f'(por ejemplo {VARIABLE_CONTRASENA}="$(bw get password medidor-<MAC>)") '
    "o corré el script en una terminal para ingresarla."
)
MENSAJE_CONTRASENA_POR_CLI = (
    "la contraseña del medidor no se acepta por línea de comando (queda en el historial y en ps): "
    f"usá la variable de entorno {VARIABLE_CONTRASENA}."
)


def obtener_contrasena_equipo(
    entorno: Mapping[str, str] | None = None,
    leer: Callable[[str], str] = getpass.getpass,
    es_tty: Callable[[], bool] = lambda: sys.stdin.isatty(),
) -> str:
    """Devuelve la contraseña del medidor desde el entorno o la pide por terminal; si no hay forma, termina."""
    entorno = os.environ if entorno is None else entorno
    contrasena = entorno.get(VARIABLE_CONTRASENA, "")
    if contrasena:
        return contrasena
    if es_tty():
        contrasena = leer("Contraseña del medidor (no se muestra): ")
        if contrasena:
            return contrasena
    raise SystemExit(f"error: {MENSAJE_FALTA_CONTRASENA}")


def agregar_argumento_password_rechazado(parser: argparse.ArgumentParser) -> None:
    """`--password` queda reconocido solo para rechazarlo con un mensaje claro (antes existía)."""
    parser.add_argument("--password", help=argparse.SUPPRESS)


def rechazar_password_por_cli(parser: argparse.ArgumentParser, valor: str | None) -> None:
    if valor is not None:
        parser.error(MENSAJE_CONTRASENA_POR_CLI)
