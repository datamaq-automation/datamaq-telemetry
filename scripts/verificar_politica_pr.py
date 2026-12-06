"""Política de PR del CI (CI-8, datamaq-automation/datamaq#213).

Tres verificaciones sobre los commits y el diff de un PR (`base..head`):

1. Formato: cada commit cumple Conventional Commits (`tipo(scope): descripción`). Los merges (más de un
   padre) se omiten con aviso.
2. Sin mezclar capas: ningún commit toca a la vez `src/` y tooling (`scripts/`, `.github/`, `.githooks/`).
3. Tamaño: adiciones más borrados ≤ 500 líneas, sin contar las exclusiones. Un PR que supera el límite pasa
   solo si su cuerpo tiene la línea `Tamaño justificado: <motivo>`; en ese caso el motivo queda en `avisos`.

Salida: un JSON con un subconjunto de los campos de CON-1 (`specs/schemas/gauntlet_resumen.schema.json`):
repo, commit, inicio, fin, duracion_total_s, estado, codigo_salida, modo, etapas, fallidos, avisos.
Código de salida: 0 si pasa, 1 si falla. Usa solo la biblioteca estándar: corre antes de crear el venv.

Uso:
    python3 scripts/verificar_politica_pr.py --base origin/develop --head HEAD --cuerpo-archivo cuerpo.md
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

LIMITE_LINEAS = 500
REPO = "datamaq-telemetry"
PREFIJOS_TOOLING = ("scripts/", ".github/", ".githooks/")
PREFIJO_PRODUCTO = "src/"
TIPOS = ("feat", "fix", "chore", "test", "docs", "refactor", "perf", "style", "build", "ci", "revert")
PATRON_CONVENTIONAL = re.compile(r"^(" + "|".join(TIPOS) + r")(\([^()\s]+\))?!?: \S.*")
PATRON_JUSTIFICACION = re.compile(r"^Tamaño justificado:[ \t]*(\S.*)$", re.MULTILINE)
PATRON_JUSTIFICACION_CAPAS = re.compile(r"^Capas justificadas:[ \t]*(\S.*)$", re.MULTILINE)
SEPARADOR = "\x1f"


@dataclass(frozen=True)
class Commit:
    hash: str
    asunto: str
    cantidad_padres: int
    archivos: tuple[str, ...]


@dataclass
class Resultado:
    etapas: list[dict] = field(default_factory=list)
    fallidos: list[dict] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


def es_excluido_del_tamano(ruta: str) -> bool:
    """Exclusiones del límite de tamaño (Issue #213): locks, migraciones autogeneradas, fixtures, snapshots y docs."""
    base = ruta.rsplit("/", 1)[-1]
    if fnmatch.fnmatch(base, "requirements*.lock") and "/" not in ruta:
        return True
    if ruta.startswith("alembic/versions/") or ruta.startswith("tests/fixtures/"):
        return True
    if ruta in ("specs/openapi.json", "specs/diseno_baseline.json"):
        return True
    if ruta.startswith("docs/") and ruta.endswith(".md") and "/" not in ruta[len("docs/") :]:
        return True
    return False


def verificar_formato(commits: list[Commit], resultado: Resultado) -> None:
    for c in commits:
        if c.cantidad_padres > 1:
            resultado.avisos.append(f"merge {c.hash[:10]} omitido de la verificación de formato")
            continue
        if not PATRON_CONVENTIONAL.match(c.asunto):
            resultado.fallidos.append(
                {
                    "etapa": 0,
                    "nombre": "formato_conventional_commits",
                    "detalle": f"commit {c.hash[:10]} fuera de formato: {c.asunto!r}",
                    "hash": c.hash,
                    "mensaje": c.asunto,
                }
            )


def verificar_capas(commits: list[Commit], resultado: Resultado, cuerpo: str = "") -> None:
    mezclados: list[tuple[Commit, list[str], list[str]]] = []
    for c in commits:
        if c.cantidad_padres > 1:
            continue
        producto = [a for a in c.archivos if a.startswith(PREFIJO_PRODUCTO)]
        tooling = [a for a in c.archivos if a.startswith(PREFIJOS_TOOLING)]
        if producto and tooling:
            mezclados.append((c, producto, tooling))
    if not mezclados:
        return
    justificacion = PATRON_JUSTIFICACION_CAPAS.search(cuerpo or "")
    if justificacion:
        hashes = ", ".join(c.hash[:10] for c, _, _ in mezclados)
        resultado.avisos.append(f"Capas justificadas: {justificacion.group(1).strip()} ({hashes})")
        return
    for c, producto, tooling in mezclados:
        resultado.fallidos.append(
            {
                "etapa": 1,
                "nombre": "sin_mezclar_capas",
                "detalle": f"commit {c.hash[:10]} mezcla src/ con tooling",
                "hash": c.hash,
                "mensaje": c.asunto,
                "archivos_src": producto,
                "archivos_tooling": tooling,
            }
        )


def lineas_del_diff(numstat: list[tuple[int, int, str]]) -> tuple[int, int]:
    """Devuelve (líneas contadas, líneas excluidas) del diff del PR. Binarios (sin conteo) no suman."""
    contadas = excluidas = 0
    for adiciones, borrados, ruta in numstat:
        total = adiciones + borrados
        if es_excluido_del_tamano(ruta):
            excluidas += total
        else:
            contadas += total
    return contadas, excluidas


def verificar_tamano(numstat: list[tuple[int, int, str]], cuerpo: str, resultado: Resultado) -> dict:
    contadas, excluidas = lineas_del_diff(numstat)
    info = {"lineas": contadas, "limite": LIMITE_LINEAS, "excluidas": excluidas}
    if contadas <= LIMITE_LINEAS:
        return info
    justificacion = PATRON_JUSTIFICACION.search(cuerpo or "")
    if justificacion:
        resultado.avisos.append(f"Tamaño justificado: {justificacion.group(1).strip()} ({contadas} líneas)")
        return info
    resultado.fallidos.append(
        {
            "etapa": 2,
            "nombre": "tamano_pr",
            "detalle": (
                f"el PR tiene {contadas} líneas contadas (límite {LIMITE_LINEAS}) y su cuerpo no tiene "
                "la línea `Tamaño justificado: <motivo>`"
            ),
        }
    )
    return info


def evaluar(
    commits: list[Commit],
    numstat: list[tuple[int, int, str]],
    cuerpo: str,
    commit_head: str,
    inicio: datetime,
    fin: datetime,
    duracion: float,
    etapas_tiempo: dict[str, float] | None = None,
) -> dict:
    """Ejecuta las tres verificaciones sobre datos ya leídos de git y arma el informe."""
    resultado = Resultado()
    tiempos = etapas_tiempo or {}
    nombres = ("formato_conventional_commits", "sin_mezclar_capas", "tamano_pr")
    tamano: dict = {}

    t0 = time.perf_counter()
    verificar_formato(commits, resultado)
    tiempos.setdefault(nombres[0], time.perf_counter() - t0)
    t0 = time.perf_counter()
    verificar_capas(commits, resultado, cuerpo)
    tiempos.setdefault(nombres[1], time.perf_counter() - t0)
    t0 = time.perf_counter()
    tamano = verificar_tamano(numstat, cuerpo, resultado)
    tiempos.setdefault(nombres[2], time.perf_counter() - t0)

    fallidos_por_etapa = {f["etapa"] for f in resultado.fallidos}
    for indice, nombre in enumerate(nombres):
        estado = "fail" if indice in fallidos_por_etapa else "pass"
        resultado.etapas.append(
            {
                "etapa": indice,
                "nombre": nombre,
                "estado": estado,
                "duracion_s": round(tiempos.get(nombre, 0.0), 4),
                "codigo_salida": 1 if estado == "fail" else 0,
            }
        )

    fallo = bool(resultado.fallidos)
    return {
        "repo": REPO,
        "commit": commit_head,
        "inicio": inicio.isoformat(),
        "fin": fin.isoformat(),
        "duracion_total_s": round(duracion, 4),
        "estado": "fail" if fallo else "pass",
        "codigo_salida": 1 if fallo else 0,
        "modo": "pr",
        "tamano": tamano,
        "etapas": resultado.etapas,
        "fallidos": resultado.fallidos,
        "avisos": resultado.avisos,
    }


VARIABLES_GIT_DE_HOOK = (
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_PREFIX",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def _entorno_sin_git_de_hook() -> dict[str, str]:
    """Quita las variables GIT_* que exporta un hook (p. ej. pre-push): si no, git lee el repo del hook y no el de `cwd`."""
    return {k: v for k, v in os.environ.items() if k not in VARIABLES_GIT_DE_HOOK}


def _git(*args: str, cwd: str | None = None) -> str:
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        check=True,
        cwd=cwd,
        env=_entorno_sin_git_de_hook(),
    ).stdout


def leer_commits(base: str, head: str, cwd: str | None = None) -> list[Commit]:
    salida = _git("log", "--reverse", f"--format=%H{SEPARADOR}%P{SEPARADOR}%s", f"{base}..{head}", cwd=cwd)
    commits: list[Commit] = []
    for linea in salida.splitlines():
        if not linea.strip():
            continue
        hash_, padres, asunto = linea.split(SEPARADOR, 2)
        archivos = tuple(
            a for a in _git("diff-tree", "--no-commit-id", "--name-only", "-r", hash_, cwd=cwd).splitlines() if a
        )
        commits.append(Commit(hash_, asunto, len(padres.split()), archivos))
    return commits


def leer_numstat(base: str, head: str, cwd: str | None = None) -> list[tuple[int, int, str]]:
    resultado: list[tuple[int, int, str]] = []
    for linea in _git("diff", "--numstat", f"{base}...{head}", cwd=cwd).splitlines():
        partes = linea.split("\t", 2)
        if len(partes) != 3 or partes[0] == "-" or partes[1] == "-":
            continue  # binarios: git no cuenta sus líneas
        resultado.append((int(partes[0]), int(partes[1]), partes[2]))
    return resultado


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verifica formato, capas y tamaño de un PR (CI-8, #213).")
    parser.add_argument("--base", required=True, help="Rama base, p. ej. origin/develop")
    parser.add_argument("--head", default="HEAD", help="Commit del PR")
    parser.add_argument("--cuerpo-archivo", help="Archivo con el cuerpo del PR (para la línea de justificación)")
    parser.add_argument("--salida-json", help="Escribe el informe JSON en esta ruta además de stdout")
    args = parser.parse_args(argv)

    cuerpo = ""
    if args.cuerpo_archivo:
        with open(args.cuerpo_archivo, encoding="utf-8") as f:
            cuerpo = f.read()

    inicio = datetime.now(timezone.utc)
    t0 = time.perf_counter()
    commit_head = _git("rev-parse", args.head).strip()
    commits = leer_commits(args.base, args.head)
    numstat = leer_numstat(args.base, args.head)
    informe = evaluar(
        commits,
        numstat,
        cuerpo,
        commit_head,
        inicio,
        datetime.now(timezone.utc),
        time.perf_counter() - t0,
    )

    texto = json.dumps(informe, ensure_ascii=False, indent=2)
    print(texto)
    if args.salida_json:
        with open(args.salida_json, "w", encoding="utf-8") as f:
            f.write(texto + "\n")
    for f in informe["fallidos"]:
        print(f"❌ {f['nombre']}: {f['detalle']}", file=sys.stderr)
    for a in informe["avisos"]:
        print(f"aviso: {a}", file=sys.stderr)
    return informe["codigo_salida"]


if __name__ == "__main__":
    sys.exit(main())
