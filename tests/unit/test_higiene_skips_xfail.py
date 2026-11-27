"""tests/unit/test_higiene_skips_xfail.py — Higiene de skips y xfail con Issue obligatorio (#390 / TST-4).

Política de calidad:
1. No se permiten skips con "TODO".
2. Todo skip, skipif o xfail debe documentar la causa citando un Issue formal con '#N'.
"""

import ast
import re
from pathlib import Path


def _obtener_archivos_test() -> list[Path]:
    raiz_tests = Path(__file__).resolve().parents[1]
    return [p for p in raiz_tests.rglob("*.py") if p.name.startswith("test_") or p.name == "conftest.py"]


def test_no_quedan_skips_con_todo():
    """Ningún test debe contener un skip o xfail con TODO (#390)."""
    patron_skip_todo = re.compile(r"(skip|skipif|xfail).*TODO", re.IGNORECASE)

    archivos = _obtener_archivos_test()
    fallos = []

    for archivo in archivos:
        contenido = archivo.read_text(encoding="utf-8", errors="replace")
        for num_linea, linea in enumerate(contenido.splitlines(), 1):
            if "test_higiene_skips_xfail.py" in str(archivo):
                continue
            if patron_skip_todo.search(linea):
                fallos.append(f"{archivo.name}:{num_linea} -> {linea.strip()}")

    assert not fallos, "Se encontraron skips/xfails con 'TODO':\n" + "\n".join(fallos)


def test_todo_skip_y_xfail_cita_issue_con_hashtag_n():
    """Todo skip, skipif o xfail estático o dinámico debe incluir una referencia #N a un Issue (#390)."""
    patron_issue = re.compile(r"#\d+")
    archivos = _obtener_archivos_test()
    fallos = []

    for archivo in archivos:
        if "test_higiene_skips_xfail.py" in str(archivo):
            continue

        contenido = archivo.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(contenido, filename=str(archivo))
        except Exception:
            continue

        for node in ast.walk(tree):
            # 1. Decoradores @pytest.mark.skip / skipif / xfail
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for dec in node.decorator_list:
                    nombre_dec = ""
                    args = []
                    keywords = {}

                    if isinstance(dec, ast.Call):
                        if isinstance(dec.func, ast.Attribute):
                            nombre_dec = dec.func.attr
                        args = dec.args
                        keywords = {kw.arg: kw.value for kw in dec.keywords if kw.arg}
                    elif isinstance(dec, ast.Attribute):
                        nombre_dec = dec.attr

                    if nombre_dec in ("skip", "skipif", "xfail"):
                        motivo_val = None
                        if "reason" in keywords:
                            val_node = keywords["reason"]
                            if isinstance(val_node, ast.Constant):
                                motivo_val = str(val_node.value)
                            elif isinstance(val_node, ast.Name):
                                # Buscar la constante en el módulo si es una variable como MOTIVO_XFAIL
                                for stmt in tree.body:
                                    if (
                                        isinstance(stmt, ast.Assign)
                                        and len(stmt.targets) == 1
                                        and isinstance(stmt.targets[0], ast.Name)
                                        and stmt.targets[0].id == val_node.id
                                        and isinstance(stmt.value, ast.Constant)
                                    ):
                                        motivo_val = str(stmt.value.value)
                        elif args:
                            # Posible argumento posicional
                            if isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
                                motivo_val = args[0].value

                        if not motivo_val or not patron_issue.search(motivo_val):
                            fallos.append(
                                f"{archivo.name}:{node.lineno} decorador @pytest.mark.{nombre_dec} sin #N (reason: {motivo_val!r})"
                            )

            # 2. Llamadas directas pytest.skip("...")
            if isinstance(node, ast.Call):
                es_pytest_skip = False
                if isinstance(node.func, ast.Attribute) and node.func.attr == "skip":
                    if isinstance(node.func.value, ast.Name) and node.func.value.id == "pytest":
                        es_pytest_skip = True

                if es_pytest_skip:
                    motivo_val = None
                    if node.args and isinstance(node.args[0], ast.Constant):
                        motivo_val = str(node.args[0].value)
                    elif node.keywords:
                        for kw in node.keywords:
                            if kw.arg in ("msg", "reason") and isinstance(kw.value, ast.Constant):
                                motivo_val = str(kw.value.value)

                    if not motivo_val or not patron_issue.search(motivo_val):
                        fallos.append(
                            f"{archivo.name}:{node.lineno} llamada pytest.skip() sin #N (motivo: {motivo_val!r})"
                        )

    assert not fallos, f"Se encontraron {len(fallos)} skips/xfails sin número de Issue (#N):\n" + "\n".join(fallos)
