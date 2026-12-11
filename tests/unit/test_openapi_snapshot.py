"""tests/unit/test_openapi_snapshot.py — Test de contrato: Snapshot de OpenAPI y detección de cambios rompientes (Issue #392 / TST-6).

Garantiza que la API pública expuesta por FastAPI coincida exactamente con la especificación
versionada en `specs/openapi.json`, protegiendo a los clientes de frontend (`app-datamaq`)
y servicios integradores contra roturas de contrato no planificadas.
"""

from __future__ import annotations

import json
from pathlib import Path

from scripts.comparar_openapi import comparar_esquemas_openapi
from src.infrastructure.fastapi.server import create_app

RAIZ = Path(__file__).resolve().parents[2]
SNAPSHOT_OPENAPI_PATH = RAIZ / "specs" / "openapi.json"
# Regex con la que Pydantic 2.13 documenta un `Decimal` recibido o devuelto como texto; 2.14 ya no la publica.
PATRON_DECIMAL_PYDANTIC = r"^(?!^[-+.]*$)[+-]?0*\d*\.?\d*$"


def _sin_variantes_de_version(nodo: object) -> object:
    """Quita solo lo que cambia entre la versión del lock y las nuevas sin cambiar la API (#398).

    FastAPI 0.167 agrega `format: binary` junto a `contentMediaType` en la subida de archivos.

    TEMPORAL: al actualizar `requirements.lock` a estas versiones, regenerar `specs/openapi.json` y borrar esta función,
    `PATRON_DECIMAL_PYDANTIC` y su test.
    """
    if isinstance(nodo, list):
        return [_sin_variantes_de_version(v) for v in nodo]
    if not isinstance(nodo, dict):
        return nodo
    limpio = {k: _sin_variantes_de_version(v) for k, v in nodo.items()}
    if "contentMediaType" in limpio and limpio.get("format") == "binary":
        del limpio["format"]
    if limpio.get("pattern") == PATRON_DECIMAL_PYDANTIC:
        del limpio["pattern"]
    return limpio


def test_normalizacion_quita_solo_las_variantes_conocidas():
    archivo = {"type": "string", "contentMediaType": "application/octet-stream", "format": "binary"}
    assert _sin_variantes_de_version(archivo) == {"type": "string", "contentMediaType": "application/octet-stream"}
    assert _sin_variantes_de_version([{"type": "string", "pattern": PATRON_DECIMAL_PYDANTIC}]) == [{"type": "string"}]
    otros = {"format": "binary", "pattern": "^[a-z]+$"}
    assert _sin_variantes_de_version(otros) == otros


def test_openapi_snapshot_coincide_con_app_actual():
    """El esquema OpenAPI generado por FastAPI debe coincidir exactamente con el snapshot en specs/openapi.json.

    Si falla, significa que se modificaron rutas, parámetros, esquemas o metadata de la API sin
    actualizar la especificación versionada.
    Para actualizar el snapshot intencionalmente:
        python scripts/comparar_openapi.py ... o regenerar specs/openapi.json
    """
    assert SNAPSHOT_OPENAPI_PATH.exists(), f"No existe el snapshot en {SNAPSHOT_OPENAPI_PATH}"

    snapshot_data = json.loads(SNAPSHOT_OPENAPI_PATH.read_text(encoding="utf-8"))
    app = create_app()
    actual_data = json.loads(json.dumps(app.openapi()))

    snapshot_data = _sin_variantes_de_version(snapshot_data)
    actual_data = _sin_variantes_de_version(actual_data)
    resultado = comparar_esquemas_openapi(snapshot_data, actual_data)

    mensaje_error = ""
    if not resultado.es_identico:
        import difflib

        s_snap = json.dumps(snapshot_data, indent=2, sort_keys=True).splitlines()
        s_act = json.dumps(actual_data, indent=2, sort_keys=True).splitlines()
        diff_lines = list(difflib.unified_diff(s_snap, s_act, fromfile="snapshot", tofile="actual", lineterm=""))
        diff_str = "\n".join(diff_lines[:60])
        mensaje_error = (
            "El esquema OpenAPI actual difiere del snapshot versionado en specs/openapi.json.\n"
            f"{resultado.resumen_texto()}\n\n"
            f"Diff de esquema (primeras 60 líneas):\n{diff_str}\n\n"
            "Si los cambios son intencionales, actualice specs/openapi.json y documente el cambio de contrato."
        )

    assert resultado.es_identico, mensaje_error


def test_comparador_openapi_idempotente():
    """Dos esquemas idénticos deben reportar es_identico=True sin cambios."""
    esquema = {
        "openapi": "3.1.0",
        "info": {"title": "Test API", "version": "1.0.0"},
        "paths": {
            "/api/v1/ejemplo": {
                "get": {
                    "summary": "Obtener ejemplo",
                    "responses": {"200": {"description": "OK"}},
                }
            }
        },
    }
    res = comparar_esquemas_openapi(esquema, esquema)
    assert res.es_identico is True
    assert not res.tiene_cambios_rompientes
    assert not res.cambios_aditivos
    assert "idénticos" in res.resumen_texto()


def test_detector_cambios_rompientes_ruta_y_metodo_eliminados():
    """Eliminar una ruta o un método HTTP debe marcarse como cambio rompiente."""
    base = {
        "openapi": "3.1.0",
        "info": {"title": "Test", "version": "1.0.0"},
        "paths": {
            "/api/v1/usuarios": {
                "get": {"responses": {"200": {"description": "OK"}}},
                "delete": {"responses": {"204": {"description": "No Content"}}},
            },
            "/api/v1/organizaciones": {
                "get": {"responses": {"200": {"description": "OK"}}},
            },
        },
    }
    nuevo = {
        "openapi": "3.1.0",
        "info": {"title": "Test", "version": "1.0.0"},
        "paths": {
            "/api/v1/usuarios": {
                "get": {"responses": {"200": {"description": "OK"}}},
                # 'delete' eliminado
            },
            # '/api/v1/organizaciones' eliminado completamente
        },
    }

    res = comparar_esquemas_openapi(base, nuevo)
    assert res.es_identico is False
    assert res.tiene_cambios_rompientes

    textos_rompientes = " ".join(res.cambios_rompientes)
    assert "Ruta eliminada '/api/v1/organizaciones'" in textos_rompientes
    assert "Método 'DELETE' eliminado en ruta '/api/v1/usuarios'" in textos_rompientes


def test_detector_cambios_rompientes_parametro_obligatorio():
    """Agregar un parámetro obligatorio o cambiar uno existente a required=True es rompiente."""
    base = {
        "openapi": "3.1.0",
        "info": {"title": "Test", "version": "1.0.0"},
        "paths": {
            "/api/v1/datos": {
                "get": {
                    "parameters": [
                        {"name": "filtro", "in": "query", "required": False, "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "OK"}},
                }
            }
        },
    }
    nuevo = {
        "openapi": "3.1.0",
        "info": {"title": "Test", "version": "1.0.0"},
        "paths": {
            "/api/v1/datos": {
                "get": {
                    "parameters": [
                        {"name": "filtro", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "token_obligatorio", "in": "header", "required": True, "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "OK"}},
                }
            }
        },
    }

    res = comparar_esquemas_openapi(base, nuevo)
    assert res.tiene_cambios_rompientes
    textos = " ".join(res.cambios_rompientes)
    assert "cambió a obligatorio" in textos
    assert "Nuevo parámetro requerido 'token_obligatorio'" in textos


def test_detector_cambios_rompientes_tipo_campo_y_propiedad_eliminada():
    """Cambiar el tipo de un campo o eliminar propiedades de respuesta/request es rompiente."""
    base = {
        "openapi": "3.1.0",
        "info": {"title": "Test", "version": "1.0.0"},
        "paths": {
            "/api/v1/items": {
                "post": {
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "id": {"type": "integer"},
                                        "nombre": {"type": "string"},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "resultado": {"type": "string"},
                                            "codigo": {"type": "integer"},
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            }
        },
    }
    nuevo = {
        "openapi": "3.1.0",
        "info": {"title": "Test", "version": "1.0.0"},
        "paths": {
            "/api/v1/items": {
                "post": {
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        # 'id' cambiado a string
                                        "id": {"type": "string"},
                                        # 'nombre' eliminado
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            # 'codigo' eliminado
                                            "resultado": {"type": "string"},
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            }
        },
    }

    res = comparar_esquemas_openapi(base, nuevo)
    assert res.tiene_cambios_rompientes
    textos = " ".join(res.cambios_rompientes)
    assert "Campo 'nombre' eliminado de request body" in textos
    assert "Tipo de campo 'id' en request body (application/json) cambió de 'integer' a 'string'" in textos
    assert "Campo 'codigo' eliminado del schema de respuesta '200'" in textos


def test_detector_cambios_aditivos():
    """Agregar nuevas rutas, métodos o campos opcionales debe clasificarse como aditivo."""
    base = {
        "openapi": "3.1.0",
        "info": {"title": "Test", "version": "1.0.0"},
        "paths": {
            "/api/v1/items": {
                "get": {
                    "responses": {"200": {"description": "OK"}},
                }
            }
        },
    }
    nuevo = {
        "openapi": "3.1.0",
        "info": {"title": "Test", "version": "1.1.0"},
        "paths": {
            "/api/v1/items": {
                "get": {
                    "parameters": [
                        {"name": "pagina", "in": "query", "required": False, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "OK"}},
                },
                "post": {
                    "responses": {"201": {"description": "Creado"}},
                },
            },
            "/api/v1/nuevo_modulo": {
                "get": {
                    "responses": {"200": {"description": "OK"}},
                }
            },
        },
    }

    res = comparar_esquemas_openapi(base, nuevo)
    assert not res.tiene_cambios_rompientes
    assert len(res.cambios_aditivos) >= 3

    textos_aditivos = " ".join(res.cambios_aditivos)
    assert "Nueva ruta agregada '/api/v1/nuevo_modulo'" in textos_aditivos
    assert "Nuevo método 'POST' en ruta '/api/v1/items'" in textos_aditivos
    assert "Nuevo parámetro opcional 'pagina'" in textos_aditivos
    assert len(res.cambios_informativos) >= 1
    assert "Versión de API cambió" in res.cambios_informativos[0]
