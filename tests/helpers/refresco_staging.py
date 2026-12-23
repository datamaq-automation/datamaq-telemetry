"""tests/helpers/refresco_staging.py — Corre scripts/refrescar_staging.sh con mysql y mysqldump simulados."""

import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts" / "refrescar_staging.sh"


def preparar_entorno_script(tmp_path: Path, *, mysql_stub: str) -> tuple[Path, Path, Path, dict[str, str]]:
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    backups = tmp_path / "backups"
    backups.mkdir()
    log = tmp_path / "calls.log"
    log.write_text("", encoding="utf-8")

    for cmd in ("ionice", "nice"):
        p = stubs / cmd
        p.write_text(f'#!/usr/bin/env bash\necho "{cmd} $*" >> "$LOG"\nexec "${{@:3}}"\n', encoding="utf-8")
        p.chmod(0o755)

    p_mysql = stubs / "mysql"
    p_mysql.write_text(f"#!/usr/bin/env bash\n{mysql_stub}\n", encoding="utf-8")
    p_mysql.chmod(0o755)

    p_dump = stubs / "mysqldump"
    p_dump.write_text(
        '#!/usr/bin/env bash\necho "mysqldump $*" >> "$LOG"\necho "-- dump simulado"\n',
        encoding="utf-8",
    )
    p_dump.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{stubs}:{env['PATH']}"
    env["LOG"] = str(log)
    env["BACKUP_DIR"] = str(backups)
    return backups, log, stubs, env
