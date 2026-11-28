#!/usr/bin/env python3
"""scripts/vigilar_migraciones.py — Vigilancia de migraciones Alembic (#394).

Implementa la política 'expandir y después contraer' (ISO/IEC 27001:2022 A.8.32):
- Rechaza drop_column, drop_table, renombres y alter_column restrictivos sin CONTRACCION = True.
- Verifica que el grafo de Alembic tenga una única cabeza lineal.
- Garantiza la inmutabilidad de down_revision en migraciones liberadas en main.
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path


def _extraer_constante_modulo(arbol: ast.AST, nombre_var: str) -> bool:
    for nodo in arbol.body if isinstance(arbol, ast.Module) else []:
        if isinstance(nodo, ast.Assign):
            for target in nodo.targets:
                if isinstance(target, ast.Name) and target.id == nombre_var:
                    if isinstance(nodo.value, ast.Constant) and bool(nodo.value.value) is True:
                        return True
    return False


def _extraer_down_revision_ast(arbol: ast.AST) -> str | tuple[str, ...] | None:
    for nodo in arbol.body if isinstance(arbol, ast.Module) else []:
        if isinstance(nodo, ast.Assign):
            for target in nodo.targets:
                if isinstance(target, ast.Name) and target.id == "down_revision":
                    if isinstance(nodo.value, ast.Constant):
                        return nodo.value.value
                    if isinstance(nodo.value, (ast.Tuple, ast.List)):
                        return tuple(str(e.value) for e in nodo.value.elts if isinstance(e, ast.Constant))
    return None


class _VisitadorUpgrade(ast.NodeVisitor):
    def __init__(self) -> None:
        self.errores: list[str] = []
        self._en_upgrade = False

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if node.name == "upgrade":
            self._en_upgrade = True
            self.generic_visit(node)
            self._en_upgrade = False
        else:
            self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if not self._en_upgrade:
            self.generic_visit(node)
            return

        fn = self._nombre_llamada(node.func)
        if fn in ("op.drop_column", "drop_column"):
            col = self._arg_str(node, 1, "column_name") or "columna"
            tabla = self._arg_str(node, 0, "table_name") or "tabla"
            self.errores.append(f"Llamada destructiva '{fn}' en '{tabla}.{col}'.")
        elif fn in ("op.drop_table", "drop_table"):
            tabla = self._arg_str(node, 0, "table_name") or "tabla"
            self.errores.append(f"Llamada destructiva '{fn}' para tabla '{tabla}'.")
        elif fn in ("op.rename_table", "rename_table"):
            self.errores.append(f"Renombre de tabla '{fn}' detectado. Debe migrarse en fases.")
        elif fn in ("op.alter_column", "alter_column"):
            if any(k.arg == "new_column_name" for k in node.keywords):
                self.errores.append(f"Renombre de columna detectado en '{fn}' vía 'new_column_name'.")
            if any(k.arg in ("type_", "type") for k in node.keywords):
                self.errores.append(f"Cambio de tipo de columna detectado en '{fn}'.")
            if any(
                k.arg == "nullable" and isinstance(k.value, ast.Constant) and k.value.value is False
                for k in node.keywords
            ):
                if not any(k.arg == "server_default" for k in node.keywords):
                    self.errores.append(f"Restricción 'nullable=False' sin 'server_default' en '{fn}'.")
        elif (
            fn in ("op.execute", "execute")
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            sql = node.args[0].value.strip().upper()
            if (
                sql.startswith("DROP TABLE")
                or " DROP COLUMN " in sql
                or (sql.startswith("ALTER TABLE") and " DROP " in sql)
            ):
                self.errores.append(f"SQL destructivo detectado en '{fn}': {sql[:50]}...")
        self.generic_visit(node)

    @staticmethod
    def _nombre_llamada(nodo: ast.AST) -> str:
        if isinstance(nodo, ast.Name):
            return nodo.id
        if isinstance(nodo, ast.Attribute):
            base = _VisitadorUpgrade._nombre_llamada(nodo.value)
            return f"{base}.{nodo.attr}" if base else nodo.attr
        return ""

    @staticmethod
    def _arg_str(node: ast.Call, pos: int, kw_name: str) -> str | None:
        for kw in node.keywords:
            if kw.arg == kw_name and isinstance(kw.value, ast.Constant):
                return str(kw.value.value)
        if len(node.args) > pos and isinstance(node.args[pos], ast.Constant):
            return str(node.args[pos].value)
        return None


def analizar_migracion_ast(contenido_o_ruta: str | Path) -> list[str]:
    """Analiza reglas de expandir-contraer. Si CONTRACCION = True, autoriza drops."""
    if isinstance(contenido_o_ruta, Path) or (
        isinstance(contenido_o_ruta, str) and "\n" not in contenido_o_ruta and Path(contenido_o_ruta).is_file()
    ):
        p = Path(contenido_o_ruta)
        codigo, origen = p.read_text(encoding="utf-8"), p.name
    else:
        codigo, origen = str(contenido_o_ruta), "<migracion>"
    try:
        arbol = ast.parse(codigo, filename=origen)
    except SyntaxError as e:
        return [f"Error de sintaxis en {origen}: {e}"]
    if _extraer_constante_modulo(arbol, "CONTRACCION") or _extraer_constante_modulo(arbol, "es_contraccion"):
        return []
    v = _VisitadorUpgrade()
    v.visit(arbol)
    return [
        f"[{origen}] Violación expandir-contraer (#394): {err} Requiere 'CONTRACCION = True' en PR dedicado."
        for err in v.errores
    ]


def verificar_cabeza_unica(ruta_alembic_ini: Path | None = None) -> list[str]:
    """Verifica que el historial de Alembic tenga una sola cabeza lineal."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    ini = ruta_alembic_ini or (Path(__file__).resolve().parents[1] / "alembic.ini")
    if not ini.is_file():
        return [f"No se encontró alembic.ini en: {ini}"]
    heads = ScriptDirectory.from_config(Config(str(ini))).get_heads()
    return [f"Múltiples cabezas en Alembic ({len(heads)}): {heads}."] if len(heads) != 1 else []


def resolver_ref_base_git(repo_dir: Path) -> str | None:
    for ref in ("origin/main", "main", "origin/develop", "develop"):
        if subprocess.run(["git", "rev-parse", "--verify", ref], cwd=repo_dir, capture_output=True).returncode == 0:
            return ref
    return None


def verificar_inmutabilidad_down_revision(repo_dir: Path, ref_base: str | None = None) -> list[str]:
    """Verifica que ninguna migración liberada en main haya modificado su down_revision."""
    base = ref_base or resolver_ref_base_git(repo_dir)
    if not base:
        return []
    res_ls = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", base, "alembic/versions"], cwd=repo_dir, capture_output=True, text=True
    )
    if res_ls.returncode != 0:
        return []
    errores: list[str] = []
    for rel in [line.strip() for line in res_ls.stdout.splitlines() if line.strip().endswith(".py")]:
        loc = repo_dir / rel
        if not loc.is_file():
            errores.append(f"Migración liberada '{rel}' eliminada localmente.")
            continue
        show = subprocess.run(["git", "show", f"{base}:{rel}"], cwd=repo_dir, capture_output=True, text=True)
        if show.returncode != 0:
            continue
        try:
            dbase = _extraer_down_revision_ast(ast.parse(show.stdout, filename=rel))
            dloc = _extraer_down_revision_ast(ast.parse(loc.read_text(encoding="utf-8"), filename=rel))
            if dbase != dloc:
                errores.append(f"Migración '{rel}' cambió down_revision: {dbase!r} -> {dloc!r} (#394).")
        except SyntaxError:
            continue
    return errores


def obtener_migraciones_nuevas(repo_dir: Path, ref_base: str | None = None) -> list[Path]:
    base = ref_base or resolver_ref_base_git(repo_dir)
    dir_v = repo_dir / "alembic" / "versions"
    if not dir_v.is_dir():
        return []
    locales = sorted(dir_v.glob("*.py"))
    if not base:
        return locales
    res = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", base, "alembic/versions"], cwd=repo_dir, capture_output=True, text=True
    )
    if res.returncode != 0:
        return locales
    base_set = set(res.stdout.splitlines())
    return [p for p in locales if f"alembic/versions/{p.name}" not in base_set]


def main() -> int:
    p = argparse.ArgumentParser(description="Vigilancia migraciones expandir-contraer (#394)")
    p.add_argument("--archivo", type=Path, help="Analiza archivo puntual.")
    p.add_argument("--todas", action="store_true", help="Analiza todas las migraciones.")
    p.add_argument("--base", type=str, default=None, help="Rama base de comparación.")
    args = p.parse_args()
    raiz = Path(__file__).resolve().parents[1]
    errs: list[str] = []
    errs.extend(verificar_cabeza_unica(raiz / "alembic.ini"))
    errs.extend(verificar_inmutabilidad_down_revision(raiz, ref_base=args.base))
    targets = (
        [args.archivo]
        if args.archivo
        else (
            sorted((raiz / "alembic" / "versions").glob("*.py"))
            if args.todas
            else obtener_migraciones_nuevas(raiz, ref_base=args.base)
        )
    )
    for mig in targets:
        if mig.name != "__init__.py":
            errs.extend(analizar_migracion_ast(mig))
    if errs:
        for e in errs:
            sys.stderr.write(f"- {e}\n")
        return 1
    print(f"✓ Vigilancia de migraciones superada ({len(targets)} verificadas).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
