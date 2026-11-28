"""scripts/comparar_openapi.py — Comparador y clasificador semántico de esquemas OpenAPI.

Compara dos especificaciones OpenAPI (versión base/snapshot vs versión actual) y clasifica
las diferencias detectadas en:
  - Cambios rompientes (breaking changes): rutas eliminadas, métodos eliminados, nuevos parámetros
    requeridos, campos eliminados o tipos modificados en request/response.
  - Cambios aditivos (non-breaking / additive): nuevas rutas, nuevos métodos, parámetros opcionales,
    campos agregados.
  - Otros cambios informativos: descripciones, títulos, resúmenes.

Uso programático:
    from scripts.comparar_openapi import comparar_esquemas_openapi
    resultado = comparar_esquemas_openapi(base_dict, nuevo_dict)
    if resultado.cambios_rompientes:
        ...

Uso CLI:
    python scripts/comparar_openapi.py specs/openapi.json specs/openapi_nuevo.json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ResultadoComparacionOpenAPI:
    """Resultado estructurado de la comparación entre dos esquemas OpenAPI."""

    es_identico: bool
    cambios_rompientes: list[str] = field(default_factory=list)
    cambios_aditivos: list[str] = field(default_factory=list)
    cambios_informativos: list[str] = field(default_factory=list)

    @property
    def tiene_diferencias(self) -> bool:
        return not self.es_identico

    @property
    def tiene_cambios_rompientes(self) -> bool:
        return len(self.cambios_rompientes) > 0

    def resumen_texto(self) -> str:
        lineas = []
        if self.es_identico:
            return "✓ Los esquemas OpenAPI son idénticos."

        if self.cambios_rompientes:
            lineas.append(f"❌ Cambios Rompientes ({len(self.cambios_rompientes)}):")
            for c in self.cambios_rompientes:
                lineas.append(f"  • [ROMPÍENTE] {c}")

        if self.cambios_aditivos:
            lineas.append(f"✨ Cambios Aditivos ({len(self.cambios_aditivos)}):")
            for c in self.cambios_aditivos:
                lineas.append(f"  • [ADITIVO] {c}")

        if self.cambios_informativos:
            lineas.append(f"[INFO] Cambios Informativos ({len(self.cambios_informativos)}):")
            for c in self.cambios_informativos:
                lineas.append(f"  • [INFO] {c}")

        return "\n".join(lineas)


def _obtener_tipo_schema(s: dict[str, Any] | None) -> str:
    if not isinstance(s, dict):
        return "desconocido"
    if "$ref" in s:
        return s["$ref"].split("/")[-1]
    tipo = s.get("type")
    if isinstance(tipo, list):
        return "/".join(str(t) for t in tipo)
    if isinstance(tipo, str):
        return tipo
    return "any"


def _comparar_parametros(
    params_base: list[dict[str, Any]],
    params_nuevo: list[dict[str, Any]],
    contexto: str,
    rompientes: list[str],
    aditivos: list[str],
) -> None:
    dict_base = {f"{p.get('name')}:{p.get('in')}": p for p in params_base if isinstance(p, dict)}
    dict_nuevo = {f"{p.get('name')}:{p.get('in')}": p for p in params_nuevo if isinstance(p, dict)}

    # Parámetros eliminados
    for clave, p_b in dict_base.items():
        if clave not in dict_nuevo:
            nombre = p_b.get("name", clave)
            ubicacion = p_b.get("in", "")
            rompientes.append(f"Parámetro '{nombre}' ({ubicacion}) eliminado en {contexto}")

    # Parámetros agregados o modificados
    for clave, p_n in dict_nuevo.items():
        nombre = p_n.get("name", clave)
        ubicacion = p_n.get("in", "")
        req_nuevo = bool(p_n.get("required", False))

        if clave not in dict_base:
            if req_nuevo:
                rompientes.append(f"Nuevo parámetro requerido '{nombre}' ({ubicacion}) agregado en {contexto}")
            else:
                aditivos.append(f"Nuevo parámetro opcional '{nombre}' ({ubicacion}) agregado en {contexto}")
        else:
            p_b = dict_base[clave]
            req_base = bool(p_b.get("required", False))
            if not req_base and req_nuevo:
                rompientes.append(
                    f"Parámetro '{nombre}' ({ubicacion}) en {contexto} cambió a obligatorio (required=True)"
                )

            # Tipo
            tipo_base = _obtener_tipo_schema(p_b.get("schema"))
            tipo_nuevo = _obtener_tipo_schema(p_n.get("schema"))
            if tipo_base != "desconocido" and tipo_nuevo != "desconocido" and tipo_base != tipo_nuevo:
                rompientes.append(
                    f"Tipo de parámetro '{nombre}' en {contexto} cambió de '{tipo_base}' a '{tipo_nuevo}'"
                )


def _comparar_request_body(
    rb_base: dict[str, Any] | None,
    rb_nuevo: dict[str, Any] | None,
    contexto: str,
    rompientes: list[str],
    aditivos: list[str],
) -> None:
    if not rb_base and not rb_nuevo:
        return

    if rb_base and not rb_nuevo:
        rompientes.append(f"Request body eliminado en {contexto}")
        return

    if not rb_base and rb_nuevo:
        if rb_nuevo.get("required", False):
            rompientes.append(f"Request body obligatorio agregado en {contexto}")
        else:
            aditivos.append(f"Request body opcional agregado en {contexto}")
        return

    assert rb_base is not None and rb_nuevo is not None
    req_base = bool(rb_base.get("required", False))
    req_nuevo = bool(rb_nuevo.get("required", False))
    if not req_base and req_nuevo:
        rompientes.append(f"Request body en {contexto} cambió a obligatorio (required=True)")

    # Comparar esquemas por content-type
    content_base = rb_base.get("content", {})
    content_nuevo = rb_nuevo.get("content", {})

    for ct, media_base in content_base.items():
        if ct not in content_nuevo:
            rompientes.append(f"Content-Type '{ct}' de request body eliminado en {contexto}")
            continue

        media_nuevo = content_nuevo[ct]
        schema_base = media_base.get("schema", {})
        schema_nuevo = media_nuevo.get("schema", {})

        props_base = schema_base.get("properties", {})
        props_nuevo = schema_nuevo.get("properties", {})
        reqs_base = set(schema_base.get("required", []))
        reqs_nuevo = set(schema_nuevo.get("required", []))

        # Propiedades eliminadas
        for prop in props_base:
            if prop not in props_nuevo:
                rompientes.append(f"Campo '{prop}' eliminado de request body ({ct}) en {contexto}")

        # Propiedades agregadas o modificadas
        for prop, p_schema_n in props_nuevo.items():
            if prop not in props_base:
                if prop in reqs_nuevo:
                    rompientes.append(f"Nuevo campo obligatorio '{prop}' agregado a request body ({ct}) en {contexto}")
                else:
                    aditivos.append(f"Nuevo campo opcional '{prop}' agregado a request body ({ct}) en {contexto}")
            else:
                if prop not in reqs_base and prop in reqs_nuevo:
                    rompientes.append(f"Campo '{prop}' en request body ({ct}) de {contexto} ahora es obligatorio")

                t_b = _obtener_tipo_schema(props_base.get(prop))
                t_n = _obtener_tipo_schema(p_schema_n)
                if t_b != "desconocido" and t_n != "desconocido" and t_b != t_n:
                    rompientes.append(
                        f"Tipo de campo '{prop}' en request body ({ct}) cambió de '{t_b}' a '{t_n}' en {contexto}"
                    )


def _comparar_responses(
    resp_base: dict[str, Any],
    resp_nuevo: dict[str, Any],
    contexto: str,
    rompientes: list[str],
    aditivos: list[str],
) -> None:
    # Respuestas exitosas eliminadas (2xx)
    for code in resp_base:
        if str(code).startswith("2") and code not in resp_nuevo:
            rompientes.append(f"Código de respuesta exitosa '{code}' eliminado en {contexto}")

    for code, r_nuevo in resp_nuevo.items():
        if code not in resp_base:
            aditivos.append(f"Nuevo código de respuesta '{code}' documentado en {contexto}")
            continue

        r_base = resp_base[code]
        c_base = r_base.get("content", {})
        c_nuevo = r_nuevo.get("content", {})

        for ct, media_base in c_base.items():
            if ct not in c_nuevo:
                rompientes.append(f"Content-type '{ct}' en respuesta '{code}' eliminado en {contexto}")
                continue
            s_base = media_base.get("schema", {})
            s_nuevo = c_nuevo[ct].get("schema", {})

            props_b = s_base.get("properties", {})
            props_n = s_nuevo.get("properties", {})

            for prop in props_b:
                if prop not in props_n:
                    rompientes.append(f"Campo '{prop}' eliminado del schema de respuesta '{code}' ({ct}) en {contexto}")

            for prop, p_schema_n in props_n.items():
                if prop not in props_b:
                    aditivos.append(f"Nuevo campo '{prop}' en schema de respuesta '{code}' ({ct}) en {contexto}")
                else:
                    t_b = _obtener_tipo_schema(props_b.get(prop))
                    t_n = _obtener_tipo_schema(p_schema_n)
                    if t_b != "desconocido" and t_n != "desconocido" and t_b != t_n:
                        rompientes.append(
                            f"Tipo de campo '{prop}' en respuesta '{code}' ({ct}) cambió de '{t_b}' a '{t_n}' en {contexto}"
                        )


def _comparar_components(
    comp_base: dict[str, Any],
    comp_nuevo: dict[str, Any],
    rompientes: list[str],
    aditivos: list[str],
) -> None:
    schemas_b = comp_base.get("schemas", {})
    schemas_n = comp_nuevo.get("schemas", {})

    for nombre in schemas_b:
        if nombre not in schemas_n:
            rompientes.append(f"Esquema de componente '{nombre}' eliminado de components/schemas")

    for nombre, s_n in schemas_n.items():
        if nombre not in schemas_b:
            aditivos.append(f"Nuevo esquema de componente '{nombre}' agregado a components/schemas")
        else:
            s_b = schemas_b[nombre]
            props_b = s_b.get("properties", {})
            props_n = s_n.get("properties", {})
            for p in props_b:
                if p not in props_n:
                    rompientes.append(f"Propiedad '{p}' eliminada del componente '{nombre}'")
            for p, p_schema_n in props_n.items():
                if p not in props_b:
                    aditivos.append(f"Nueva propiedad '{p}' en componente '{nombre}'")
                else:
                    t_b = _obtener_tipo_schema(props_b.get(p))
                    t_n = _obtener_tipo_schema(p_schema_n)
                    if t_b != "desconocido" and t_n != "desconocido" and t_b != t_n:
                        rompientes.append(f"Propiedad '{p}' en componente '{nombre}' cambió de '{t_b}' a '{t_n}'")


def _normalizar_para_comparacion(obj: Any) -> Any:
    """Normaliza un objeto serializándolo y deserializándolo a JSON para uniformar tipos."""
    try:
        return json.loads(json.dumps(obj))
    except (TypeError, ValueError):
        return obj


def comparar_esquemas_openapi(base: dict[str, Any], nuevo: dict[str, Any]) -> ResultadoComparacionOpenAPI:
    """Compara dos diccionarios OpenAPI y retorna el resultado clasificado."""
    # Normalización para evitar falsos positivos por tuplas vs listas u orden en tipos heterogéneos
    base_norm = _normalizar_para_comparacion(base)
    nuevo_norm = _normalizar_para_comparacion(nuevo)

    # Verificación de igualdad estricta inicial
    if base_norm == nuevo_norm:
        return ResultadoComparacionOpenAPI(es_identico=True)

    base = base_norm if isinstance(base_norm, dict) else base
    nuevo = nuevo_norm if isinstance(nuevo_norm, dict) else nuevo

    rompientes: list[str] = []
    aditivos: list[str] = []
    informativos: list[str] = []

    # 1. Info & metadata
    info_b = base.get("info", {})
    info_n = nuevo.get("info", {})
    if info_b.get("version") != info_n.get("version"):
        informativos.append(f"Versión de API cambió de '{info_b.get('version')}' a '{info_n.get('version')}'")
    if info_b.get("title") != info_n.get("title"):
        informativos.append(f"Título de API cambió de '{info_b.get('title')}' a '{info_n.get('title')}'")
    if info_b.get("description") != info_n.get("description"):
        informativos.append("Descripción de API fue modificada")

    # 2. Paths
    paths_b = base.get("paths", {})
    paths_n = nuevo.get("paths", {})

    metodos_http = {"get", "post", "put", "patch", "delete", "options", "head"}

    # Rutas eliminadas
    for ruta in paths_b:
        if ruta not in paths_n:
            rompientes.append(f"Ruta eliminada '{ruta}'")
            continue

        item_b = paths_b[ruta]
        item_n = paths_n[ruta]

        for m in metodos_http:
            if m in item_b and m not in item_n:
                rompientes.append(f"Método '{m.upper()}' eliminado en ruta '{ruta}'")

    # Rutas agregadas o analizadas
    for ruta, item_n in paths_n.items():
        if ruta not in paths_b:
            aditivos.append(f"Nueva ruta agregada '{ruta}'")
            continue

        item_b = paths_b[ruta]

        for m in metodos_http:
            if m in item_n and m not in item_b:
                aditivos.append(f"Nuevo método '{m.upper()}' en ruta '{ruta}'")
                continue

            if m in item_n and m in item_b:
                op_b = item_b[m]
                op_n = item_n[m]
                ctx = f"'{m.upper()} {ruta}'"

                # Parámetros
                _comparar_parametros(
                    op_b.get("parameters", []),
                    op_n.get("parameters", []),
                    ctx,
                    rompientes,
                    aditivos,
                )

                # Request body
                _comparar_request_body(
                    op_b.get("requestBody"),
                    op_n.get("requestBody"),
                    ctx,
                    rompientes,
                    aditivos,
                )

                # Responses
                _comparar_responses(
                    op_b.get("responses", {}),
                    op_n.get("responses", {}),
                    ctx,
                    rompientes,
                    aditivos,
                )

                # Metadatos informativos de operación
                for campo_meta in ("summary", "description", "operationId", "deprecated"):
                    v_b = op_b.get(campo_meta)
                    v_n = op_n.get(campo_meta)
                    if v_b != v_n:
                        informativos.append(f"Metadato '{campo_meta}' modificado en {ctx}")

                tags_b = set(op_b.get("tags") or [])
                tags_n = set(op_n.get("tags") or [])
                if tags_b != tags_n:
                    informativos.append(f"Tags modificados en {ctx}: {sorted(tags_b)} -> {sorted(tags_n)}")

    # 3. Components
    _comparar_components(
        base.get("components", {}),
        nuevo.get("components", {}),
        rompientes,
        aditivos,
    )

    if not rompientes and not aditivos and not informativos:
        informativos.append("Diferencias menores en metadatos o estructura OpenAPI no clasificadas")

    return ResultadoComparacionOpenAPI(
        es_identico=False,
        cambios_rompientes=rompientes,
        cambios_aditivos=aditivos,
        cambios_informativos=informativos,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Compara dos esquemas OpenAPI y clasifica cambios.")
    parser.add_argument("base", type=Path, help="Ruta al archivo OpenAPI base (snapshot)")
    parser.add_argument("nuevo", type=Path, help="Ruta al archivo OpenAPI nuevo")
    parser.add_argument("--strict", action="store_true", help="Falla (código 1) si hay cualquier diferencia")
    parser.add_argument(
        "--fail-on-breaking", action="store_true", help="Falla (código 1) solo si hay cambios rompientes"
    )

    args = parser.parse_args()

    if not args.base.exists():
        print(f"Error: no existe {args.base}", file=sys.stderr)
        return 2
    if not args.nuevo.exists():
        print(f"Error: no existe {args.nuevo}", file=sys.stderr)
        return 2

    base_data = json.loads(args.base.read_text(encoding="utf-8"))
    nuevo_data = json.loads(args.nuevo.read_text(encoding="utf-8"))

    res = comparar_esquemas_openapi(base_data, nuevo_data)
    print(res.resumen_texto())

    if args.strict and res.tiene_diferencias:
        return 1
    if args.fail_on_breaking and res.tiene_cambios_rompientes:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
