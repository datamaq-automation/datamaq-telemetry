"""tests/unit/test_verificar_respaldo.py — Tests de cifrado y verificación de respaldos (#350)."""

import gzip
import json
from pathlib import Path

import pytest

from scripts.verificar_respaldo import ErrorRespaldo, cifrar_respaldo, main, verificar_respaldo

CLAVE_HEX = "0123456789abcdef" * 4  # 32 bytes (AES-256)
OTRA_CLAVE_HEX = "fedcba9876543210" * 4


def test_cifrar_y_verificar_respaldo_gzip_con_restauracion_sqlite(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY_HEX", CLAVE_HEX)
    dump_gz = tmp_path / "backup.sql.gz"
    sql = b"CREATE TABLE audit_test (id INTEGER PRIMARY KEY, valor TEXT);\nINSERT INTO audit_test VALUES (1, 'ok');"
    dump_gz.write_bytes(gzip.compress(sql))
    enc = tmp_path / "backup.sql.gz.enc"
    evidencia = tmp_path / "evidencia.json"

    res_cif = cifrar_respaldo(dump_gz, enc, bytes.fromhex(CLAVE_HEX))
    assert enc.is_file()
    assert Path(res_cif["archivo_sha256"]).is_file()
    # El archivo cifrado no contiene texto plano del SQL
    assert b"CREATE TABLE" not in enc.read_bytes()

    rc = main(
        [
            "verificar",
            "--entrada",
            str(enc),
            "--probar-sqlite",
            "--salida-json",
            str(evidencia),
        ]
    )
    assert rc == 0
    datos = json.loads(evidencia.read_text(encoding="utf-8"))
    assert datos["resultado"] == "ok"
    assert datos["sha256_verificado"] is True
    assert datos["descifrado_ok"] is True
    assert datos["tablas_restauradas"] == 1


def test_verificar_respaldo_falla_si_clave_incorrecta(tmp_path: Path):
    dump = tmp_path / "backup.sql"
    dump.write_text("CREATE TABLE t (id INT);", encoding="utf-8")
    enc = tmp_path / "backup.sql.enc"
    cifrar_respaldo(dump, enc, bytes.fromhex(CLAVE_HEX))

    with pytest.raises(ErrorRespaldo, match="clave incorrecta"):
        verificar_respaldo(enc, bytes.fromhex(OTRA_CLAVE_HEX))


def test_verificar_respaldo_aborta_si_hash_no_coincide_o_archivo_manipulado(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY_HEX", CLAVE_HEX)
    dump = tmp_path / "backup.sql"
    dump.write_text("CREATE TABLE t (id INT);", encoding="utf-8")
    enc = tmp_path / "backup.sql.enc"
    cifrar_respaldo(dump, enc, bytes.fromhex(CLAVE_HEX))

    # Manipular último byte del archivo cifrado
    crudo = bytearray(enc.read_bytes())
    crudo[-1] ^= 0xFF
    enc.write_bytes(bytes(crudo))

    rc = main(["verificar", "--entrada", str(enc)])
    assert rc == 1
