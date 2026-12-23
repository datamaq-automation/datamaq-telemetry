"""tests/unit/test_guarda_ownership_rutas.py — Prueba-guarda: toda ruta con planta o dispositivo debe tener guard.

Una ruta que recibe `planta_id` o un identificador de dispositivo tiene que depender de
`resolver_planta_permitida` o `verificar_propiedad_dispositivo`, directa o transitivamente (en la ruta o en el
include del router). Si alguna se agrega sin guard, esta prueba falla. Las excepciones van en `EXCEPCIONES`, cada una
con su justificación.
"""

from fastapi.routing import APIRoute

from src.infrastructure.fastapi.server import create_app

GUARDS = {"resolver_planta_permitida", "verificar_propiedad_dispositivo"}
PARAMETROS_SENSIBLES = {"planta_id", "dispositivo_id", "device_id", "id_o_uid", "dispositivo"}

# (método, path completo) -> justificación. Cada excepción debe tener su guard real verificado en otro lugar.
EXCEPCIONES: dict[tuple[str, str], str] = {
    ("GET", "/api/v1/alertas"): (
        "El guard vive en el handler: resolver_planta_permitida cuando llega planta_id; sin planta_id filtra por "
        "las plantas permitidas y por la organización del token (cubierto por test_aislamiento_alertas.py)."
    ),
    ("GET", "/api/v1/admin/auditoria/cambios-ti"): (
        "Rol admin (requiere_rol_superadmin) y alcance por organización en el caso de uso: _alcance limita a la "
        "organización del token; solo el superadmin ve todas."
    ),
}


def _nombres_de_dependencias(dependant, acumulado: set[str]) -> set[str]:
    for sub in dependant.dependencies:
        acumulado.add(getattr(sub.call, "__name__", ""))
        _nombres_de_dependencias(sub, acumulado)
    return acumulado


def _nombres_de_dependencias_del_include(context) -> set[str]:
    nombres: set[str] = set()
    for dep in getattr(context, "dependencies", None) or []:
        nombres.add(getattr(getattr(dep, "dependency", None), "__name__", ""))
    return nombres


def _revisar_rutas() -> tuple[list[str], int]:
    """Devuelve (rutas infractoras, cantidad de pares método/ruta revisados)."""
    app = create_app()
    infractoras: list[str] = []
    revisadas = 0
    for incluido in app.routes:
        original = getattr(incluido, "original_router", None)
        if original is None:
            continue
        contexto = getattr(incluido, "include_context", None)
        prefijo = getattr(contexto, "prefix", "") or ""
        guards_del_include = _nombres_de_dependencias_del_include(contexto)
        for route in original.routes:
            if not isinstance(route, APIRoute):
                continue
            params = {p.name for p in route.dependant.path_params} | {p.name for p in route.dependant.query_params}
            if not params & PARAMETROS_SENSIBLES:
                continue
            guards = _nombres_de_dependencias(route.dependant, set()) | guards_del_include
            for metodo in sorted(route.methods):
                ruta_completa = f"{prefijo}{route.path}"
                if (metodo, ruta_completa) in EXCEPCIONES:
                    continue
                revisadas += 1
                if not guards & GUARDS:
                    infractoras.append(f"{metodo} {ruta_completa}")
    return infractoras, revisadas


def test_toda_ruta_con_planta_o_dispositivo_tiene_guard_de_ownership():
    infractoras, revisadas = _revisar_rutas()
    # Sanidad: si el descubrimiento de rutas se rompiera, la prueba pasaría sin revisar nada.
    assert revisadas >= 10
    assert infractoras == []
