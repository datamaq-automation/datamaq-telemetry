#!/usr/bin/env python3
"""scripts/verificar_respaldo.py — Cifrado AES-256-GCM y verificación SHA-256 de respaldos (#350)."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sqlite3
import sys
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

CABECERA_FORMATO = b"DMQBKP1\x00"
TAMANO_NONCE = 12


class ErrorRespaldo(Exception):
    """Error controlado en cifrado, integridad o restauración de respaldo."""


def _obtener_clave(clave_hex: str | None, clave_env: str | None) -> bytes:
    cruda = clave_hex if clave_hex is not None else (os.environ.get(clave_env, "") if clave_env else "")
    cruda = cruda.strip()
    if not cruda:
        raise ErrorRespaldo("No se proveyó clave de cifrado (use --clave-env).")
    try:
        clave = bytes.fromhex(cruda)
    except ValueError as exc:
        raise ErrorRespaldo("La clave de cifrado debe ser hexadecimal válida (64 caracteres = 32 bytes).") from exc
    if len(clave) != 32:
        raise ErrorRespaldo(f"Longitud de clave inválida: se esperan 32 bytes (AES-256), recibidos {len(clave)}.")
    return clave


def _sha256_archivo(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(65536), b""):
            h.update(bloque)
    return h.hexdigest()


def cifrar_respaldo(entrada: Path, salida: Path, clave: bytes) -> dict[str, object]:
    """Comprime (si no es .gz) o toma .gz y cifra con AES-256-GCM, generando archivo .sha256."""
    if not entrada.is_file():
        raise ErrorRespaldo(f"No existe el archivo de respaldo: {entrada}")

    datos = entrada.read_bytes()
    nonce = os.urandom(TAMANO_NONCE)
    cifrado = AESGCM(clave).encrypt(nonce, datos, CABECERA_FORMATO)

    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_bytes(CABECERA_FORMATO + nonce + cifrado)
    os.chmod(salida, 0o600)

    digest = _sha256_archivo(salida)
    ruta_hash = Path(f"{salida}.sha256")
    ruta_hash.write_text(f"{digest}  {salida.name}\n", encoding="utf-8")
    os.chmod(ruta_hash, 0o600)

    return {
        "archivo_cifrado": str(salida),
        "archivo_sha256": str(ruta_hash),
        "sha256": digest,
        "tamano_bytes": salida.stat().st_size,
    }


def verificar_respaldo(
    entrada: Path,
    clave: bytes,
    *,
    probar_restauracion_sqlite: bool = False,
) -> dict[str, object]:
    """Verifica .sha256, descifra AES-256-GCM, valida gzip y opcionalmente ensaya restauración SQL."""
    inicio = time.monotonic()
    if not entrada.is_file():
        raise ErrorRespaldo(f"No existe el archivo cifrado: {entrada}")

    ruta_hash = Path(f"{entrada}.sha256")
    if not ruta_hash.is_file():
        raise ErrorRespaldo(f"Falta archivo de integridad esperado: {ruta_hash}")

    esperado = ruta_hash.read_text(encoding="utf-8").strip().split()[0].lower()
    actual = _sha256_archivo(entrada)
    if actual != esperado:
        raise ErrorRespaldo(f"Integridad SHA-256 comprometida: esperado={esperado}, actual={actual}.")

    contenido = entrada.read_bytes()
    if not contenido.startswith(CABECERA_FORMATO) or len(contenido) <= len(CABECERA_FORMATO) + TAMANO_NONCE:
        raise ErrorRespaldo("Formato de archivo cifrado inválido o corrupto.")

    inicio_nonce = len(CABECERA_FORMATO)
    nonce = contenido[inicio_nonce : inicio_nonce + TAMANO_NONCE]
    ciphertext = contenido[inicio_nonce + TAMANO_NONCE :]

    try:
        plano = AESGCM(clave).decrypt(nonce, ciphertext, CABECERA_FORMATO)
    except InvalidTag as exc:
        raise ErrorRespaldo("Fallo al descifrar respaldo: clave incorrecta o archivo manipulado.") from exc

    # Validar gzip si el contenido viene comprimido
    if plano[:2] == b"\x1f\x8b":
        try:
            plano = gzip.decompress(plano)
        except OSError as exc:
            raise ErrorRespaldo(f"Stream gzip corrupto tras descifrar: {exc}") from exc

    tablas_restauradas = 0
    if probar_restauracion_sqlite:
        sql_texto = plano.decode("utf-8")
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(sql_texto)
            tablas_restauradas = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        finally:
            conn.close()

    duracion = round(time.monotonic() - inicio, 4)
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "resultado": "ok",
        "sha256_verificado": True,
        "descifrado_ok": True,
        "tamano_restaurado_bytes": len(plano),
        "tablas_restauradas": tablas_restauradas,
        "duracion_s": duracion,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cifrado y verificación de respaldos (#350).")
    sub = parser.add_subparsers(dest="accion", required=True)

    for nombre in ("cifrar", "verificar"):
        p = sub.add_parser(nombre)
        p.add_argument("--entrada", required=True, type=Path)
        if nombre == "cifrar":
            p.add_argument("--salida", required=True, type=Path)
        else:
            p.add_argument("--probar-sqlite", action="store_true")
            p.add_argument("--salida-json", type=Path, default=None)
        p.add_argument("--clave-env", default="BACKUP_ENCRYPTION_KEY_HEX")

    args = parser.parse_args(argv)
    try:
        clave = _obtener_clave(None, args.clave_env)
        if args.accion == "cifrar":
            res = cifrar_respaldo(args.entrada, args.salida, clave)
            print(json.dumps(res, ensure_ascii=False))
            return 0

        res = verificar_respaldo(
            args.entrada,
            clave,
            probar_restauracion_sqlite=args.probar_sqlite,
        )
        if args.salida_json is not None:
            args.salida_json.parent.mkdir(parents=True, exist_ok=True)
            args.salida_json.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(res, ensure_ascii=False))
        return 0
    except ErrorRespaldo as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
