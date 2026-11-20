"""scripts/check_pending_migrations.py — Comprobación programática de migraciones Alembic pendientes.

Determina si existen migraciones de base de datos pendientes entre la revisión
actual persistida en la base de datos y los heads del repositorio, y evalúa
si alguna requiere exclusividad DDL para optimizar el downtime del despliegue (#259).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import Script, ScriptDirectory
from sqlalchemy import create_engine

_PATRONES_EXCLUSIVIDAD_DDL: tuple[str, ...] = (
    "PARTITION BY",
    "REMOVE PARTITIONING",
    "DROP TABLE",
    "DROP_TABLE",
    "DROP COLUMN",
    "DROP_COLUMN",
    "TELEMETRY_INSTANTANEOUS",
)


def _extraer_cuerpo_upgrade(codigo: str) -> str:
    """Aísla el cuerpo de la función upgrade() para ignorar operaciones de downgrade()."""
    partes = codigo.split("def upgrade")
    if len(partes) < 2:
        return codigo
    cuerpo = partes[1]
    if "def downgrade" in cuerpo:
        cuerpo = cuerpo.split("def downgrade")[0]
    return cuerpo


def evaluar_exclusividad_ddl(rev: Script) -> tuple[bool, str]:
    """Evalúa si una revisión específica de Alembic requiere exclusividad DDL."""
    # 1. Atributo explícito en el módulo Python
    mod = getattr(rev, "module", None)
    if mod is not None:
        if getattr(mod, "REQUIRES_DOWNTIME", False) or getattr(mod, "REQUIRES_EXCLUSIVE_DDL", False):
            return True, f"Revisión {rev.revision} declara REQUIRES_DOWNTIME/REQUIRES_EXCLUSIVE_DDL explícito"

    # 2. Análisis estático del cuerpo de upgrade() en el archivo de migración
    path = getattr(rev, "path", None)
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                codigo = f.read()
                cuerpo_upgrade_upper = _extraer_cuerpo_upgrade(codigo).upper()
                for patron in _PATRONES_EXCLUSIVIDAD_DDL:
                    if patron in cuerpo_upgrade_upper:
                        return True, f"Revisión {rev.revision} contiene operación DDL sensible en upgrade(): '{patron}'"
        except OSError:
            pass

    return False, "Migración segura para ejecución concurrente u online"


def obtener_revisiones_pendientes(
    script_dir: ScriptDirectory,
    current_rev: str | None,
    heads: list[str],
) -> list[Script]:
    """Devuelve la lista de revisiones de Alembic pendientes por aplicar."""
    if not heads:
        return []

    # En este proyecto siempre hay una única rama lineal de migraciones
    head = heads[0]
    if current_rev == head:
        return []

    pendientes: list[Script] = []
    for rev in script_dir.walk_revisions():
        if rev.revision == current_rev:
            break
        pendientes.append(rev)

    return pendientes


def inspeccionar_migraciones(
    alembic_ini_path: str = "alembic.ini",
    db_url: str | None = None,
) -> dict[str, Any]:
    """Inspecciona la base de datos y el directorio de Alembic para reportar pendientes."""
    if not os.path.exists(alembic_ini_path):
        raise FileNotFoundError(f"No se encontró el archivo de configuración {alembic_ini_path}")

    config = Config(alembic_ini_path)
    script_dir = ScriptDirectory.from_config(config)
    heads = script_dir.get_heads()

    # Resolver URL de base de datos
    url_final = db_url or os.environ.get("DATABASE_URL")
    if not url_final:
        from src.infrastructure.settings.config import get_settings

        url_final = get_settings().database_url

    engine = create_engine(url_final)
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn)
        current_rev = ctx.get_current_revision()

    pendientes = obtener_revisiones_pendientes(script_dir, current_rev, heads)

    detalles_pendientes = []
    requires_exclusive_ddl = False
    motivo_general = "Base de datos al día con head"

    for rev in pendientes:
        exclusivo, motivo = evaluar_exclusividad_ddl(rev)
        if exclusivo:
            requires_exclusive_ddl = True
            motivo_general = motivo
        detalles_pendientes.append(
            {
                "revision": rev.revision,
                "doc": rev.doc or "",
                "requires_exclusive_ddl": exclusivo,
                "reason": motivo,
            }
        )

    if pendientes and not requires_exclusive_ddl:
        motivo_general = f"{len(pendientes)} migración(es) pendiente(s) aplicables en línea (sin DDL exclusivo)"

    return {
        "current_revision": current_rev,
        "head_revisions": heads,
        "pending_count": len(pendientes),
        "pending_revisions": detalles_pendientes,
        "requires_exclusive_ddl": requires_exclusive_ddl,
        "reason": motivo_general,
    }


def parse_args(args: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Comprobador de migraciones Alembic pendientes.")
    parser.add_argument("--alembic-ini", default="alembic.ini", help="Ruta al archivo alembic.ini")
    parser.add_argument("--database-url", default=None, help="Override opcional de DATABASE_URL")
    parser.add_argument("--has-pending", action="store_true", help="Sale con código 0 si hay pendientes, 1 si no")
    parser.add_argument(
        "--requires-exclusive-ddl",
        action="store_true",
        help="Sale con código 0 si requiere DDL exclusivo, 1 si no",
    )
    return parser.parse_args(args)


def main() -> int:
    args = parse_args()
    try:
        resultado = inspeccionar_migraciones(
            alembic_ini_path=args.alembic_ini,
            db_url=args.database_url,
        )
    except Exception as exc:
        sys.stderr.write(f"ERROR: No se pudieron inspeccionar las migraciones: {exc}\n")
        return 2

    # Imprimir resultado JSON en stdout para consumo desde bash u otros procesos
    print(json.dumps(resultado, indent=2))

    if args.has_pending:
        return 0 if resultado["pending_count"] > 0 else 1
    if args.requires_exclusive_ddl:
        return 0 if resultado["requires_exclusive_ddl"] else 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
