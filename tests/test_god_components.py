"""tests/test_god_components.py — Auditoría de Componentes Dios (responsabilidad única) en src/.

Audita la cohesión y sobrecarga de responsabilidades en clases (Decisión 2026-11-27, GAU-5 #382):
  - GOD_CLASS: clase con más de CLASS_METHODS_THRESHOLD (20) métodos definidos.

Nota de arquitectura (Desacoplamiento y Dueño Único por Métrica):
  Las métricas de tamaño de líneas de código (LOC de archivo, clase y función) pertenecen
  exclusivamente al script y gate autoritativo `scripts/verify_code_size.py` (550/300/75 líneas).
  Este test audita exclusivamente la sobrecarga estructural de métodos por clase.
"""

from __future__ import annotations

import ast
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

CLASS_METHODS_THRESHOLD = 20


@dataclass(frozen=True)
class Finding:
    kind: str
    path: str
    name: str
    line: int
    metric: int
    threshold: int


def find_project_root(start_path: Path | None = None) -> Path:
    """Encuentra la raíz del proyecto buscando el directorio 'src' hacia arriba."""
    current = (start_path or Path.cwd()).resolve()
    for parent in [current, *current.parents]:
        if (parent / "src").is_dir():
            return parent
    return Path.cwd().resolve()


def scan_file(path: Path, root: Path) -> list[Finding]:
    findings: list[Finding] = []
    rel_path = path.relative_to(root).as_posix()

    try:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(path))
    except Exception:
        return findings

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            method_count = sum(1 for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
            if method_count > CLASS_METHODS_THRESHOLD:
                findings.append(
                    Finding("GOD_CLASS", rel_path, node.name, node.lineno, method_count, CLASS_METHODS_THRESHOLD)
                )

    return findings


def scan_src(root_dir: Path | None = None) -> list[Finding]:
    root = root_dir or find_project_root()
    src_dir = root / "src"
    if not src_dir.exists():
        return []

    findings: list[Finding] = []
    for path in sorted(src_dir.rglob("*.py")):
        if path.name == "__init__.py" or "__pycache__" in path.parts:
            continue
        findings.extend(scan_file(path, root))
    return findings


def format_findings(findings: list[Finding]) -> str:
    lines = []
    for f in findings:
        lines.append(f"  • [{f.kind}] {f.path}:{f.line} '{f.name}' ({f.metric} métodos > umbral {f.threshold})")
    return "\n".join(lines)


# ==============================================================================
# Suite de Pruebas Pytest (aviso de diseño, GAU-5 #382)
# ==============================================================================


def test_no_god_components_report():
    """Reporta clases con excesiva cantidad de métodos en src/ como aviso de criterio (#382)."""
    findings = scan_src()
    if findings:
        print(f"\n⚠️  {len(findings)} candidatos a GOD_CLASS (>20 métodos) detectados:\n{format_findings(findings)}")


# ==============================================================================
# CLI Runner Independiente
# ==============================================================================


def main() -> None:
    strict = "--strict" in sys.argv
    as_json = "--json" in sys.argv

    findings = scan_src()

    if as_json:
        print(json.dumps([asdict(f) for f in findings], ensure_ascii=False, indent=2))
    else:
        print("=" * 70)
        print("🔍  AUDITORÍA DE COMPONENTES DIOS (God Classes por métodos)")
        print("=" * 70)
        if findings:
            print(f"\n⚠️  {len(findings)} hallazgos:\n{format_findings(findings)}")
        else:
            print("\n✅ No se detectaron Clases Dios en src/.")
        print("=" * 70)

    if strict and findings:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
