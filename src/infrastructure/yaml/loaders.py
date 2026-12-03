# src/infrastructure/yaml/loaders.py
import copy
import glob
import os
import threading
from collections.abc import Callable
from typing import Any

import structlog
import yaml

logger = structlog.get_logger(__name__)

_cache_por_firma: dict[tuple[str, str], tuple[tuple, Any]] = {}
_cache_lock = threading.Lock()


def _firma_yaml(data_dir: str) -> tuple:
    """Huella barata (solo `os.stat`) de los YAML bajo `data_dir`: ruta, mtime y tamaño de cada archivo, más el
    mtime de cada directorio para detectar archivos agregados o borrados. Cambia con cualquier `git pull` de data/."""
    huella: list[tuple] = []
    for raiz, dirs, archivos in os.walk(data_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        huella.append((raiz, os.stat(raiz).st_mtime_ns))
        for nombre in sorted(archivos):
            if nombre.endswith((".yml", ".yaml")):
                st = os.stat(os.path.join(raiz, nombre))
                huella.append((raiz, nombre, st.st_mtime_ns, st.st_size))
    return tuple(huella)


def _cargar_con_cache(clave: str, data_dir: str, cargar: Callable[[str], Any]) -> Any:
    """Parsea una sola vez mientras los YAML no cambien (#14: cada request del unifilar parseaba data/ ~40 veces).

    Se invalida por mtime, no por la vida del proceso: data/ se actualiza con `git pull` sin reiniciar el servicio.
    Devuelve una copia profunda (~0,5 ms contra ~165 ms de un parseo): un consumidor que mute el resultado, o una
    lista que escape por referencia a una entidad (p. ej. `orden_fases`), no puede corromper la caché compartida.
    """
    firma = _firma_yaml(data_dir)
    indice = (clave, os.path.realpath(data_dir))
    with _cache_lock:
        cacheado = _cache_por_firma.get(indice)
        if cacheado is None or cacheado[0] != firma:
            cacheado = (firma, cargar(data_dir))
            _cache_por_firma[indice] = cacheado
    return copy.deepcopy(cacheado[1])


def limpiar_cache_yaml() -> None:
    with _cache_lock:
        _cache_por_firma.clear()


def cargar_yaml_seguro(file_path: str) -> dict | list | None:
    """Carga y parsea un archivo YAML de forma segura."""
    if not os.path.exists(file_path):
        return None
    try:
        with open(file_path, encoding="utf-8") as f:
            contenido = yaml.safe_load(f)
            if isinstance(contenido, (dict, list)):
                return contenido
    except Exception as exc:
        logger.warning("yaml_carga_fallida", ruta=file_path, error=str(exc))
        return None
    return None


def _cargar_unifilar_nodos(planta_folder: str) -> list[dict] | None:
    """Lee nodos de unifilar.yml o unifilar.yaml."""
    candidates = [
        os.path.join(planta_folder, "unifilar.yml"),
        os.path.join(planta_folder, "unifilar.yaml"),
    ]
    for ufile in candidates:
        content = cargar_yaml_seguro(ufile)
        if isinstance(content, dict) and "nodos" in content and isinstance(content["nodos"], list):
            return content["nodos"]
        if isinstance(content, list):
            return [x for x in content if isinstance(x, dict)]
    return None


def _cargar_layout_data(
    planta_folder: str,
) -> tuple[list[dict] | None, list[dict] | None, str | None]:
    """Lee zonas, dispositivos y svg_url desde layout.yml o layout.yaml."""
    candidates = [
        os.path.join(planta_folder, "layout.yml"),
        os.path.join(planta_folder, "layout.yaml"),
    ]
    for lfile in candidates:
        content = cargar_yaml_seguro(lfile)
        if isinstance(content, dict):
            zonas = content.get("zonas") if isinstance(content.get("zonas"), list) else None
            disp = content.get("dispositivos") or content.get("dispositivos_layout")
            dispositivos = disp if isinstance(disp, list) else None
            svg_url = content.get("plano_svg_url")
            return zonas, dispositivos, svg_url
    return None, None, None


def _cargar_planta_modular(planta_folder: str) -> dict | None:
    """Carga la definición y artefactos de una planta modular."""
    planta_id = os.path.basename(planta_folder)
    candidates = [
        os.path.join(planta_folder, "planta.yml"),
        os.path.join(planta_folder, "planta.yaml"),
    ]
    p_data: dict | None = None
    for pfile in candidates:
        content = cargar_yaml_seguro(pfile)
        if isinstance(content, dict):
            p_data = content
            break

    if not p_data:
        return None

    if "id" not in p_data:
        p_data["id"] = planta_id

    nodos = _cargar_unifilar_nodos(planta_folder)
    if nodos is not None:
        p_data["nodos_unifilar"] = nodos

    zonas, dispositivos, svg_url = _cargar_layout_data(planta_folder)
    if zonas is not None:
        p_data["zonas"] = zonas
    if dispositivos is not None:
        p_data["dispositivos_layout"] = dispositivos
    if svg_url is not None:
        p_data["layout_svg_url"] = svg_url

    return p_data


def cargar_organizaciones_modulares(data_dir: str) -> dict[str, dict]:
    """Soporte modular ISA-95: {data_dir}/organizaciones/{org_id}/."""
    cargadas: dict[str, dict] = {}
    pattern_modular = os.path.join(data_dir, "organizaciones", "*")
    for org_folder in glob.glob(pattern_modular):
        if not os.path.isdir(org_folder):
            continue
        org_id = os.path.basename(org_folder)
        candidates = [
            os.path.join(org_folder, "organizacion.yml"),
            os.path.join(org_folder, "organizacion.yaml"),
        ]
        org_data: dict | None = None
        for ofile in candidates:
            content = cargar_yaml_seguro(ofile)
            if isinstance(content, dict):
                org_data = content
                break

        if not org_data:
            continue

        if "id" not in org_data:
            org_data["id"] = org_id

        plantas_list = org_data.setdefault("plantas", [])
        plantas_dir = os.path.join(org_folder, "plantas")
        if os.path.isdir(plantas_dir):
            for planta_folder in glob.glob(os.path.join(plantas_dir, "*")):
                if not os.path.isdir(planta_folder):
                    continue
                p_data = _cargar_planta_modular(planta_folder)
                if p_data:
                    existing = next(
                        (p for p in plantas_list if str(p.get("id")) == str(p_data["id"])),
                        None,
                    )
                    if not existing:
                        plantas_list.append(p_data)

        cargadas[str(org_data["id"])] = org_data
    return cargadas


def _extraer_items_organizaciones(contenido: dict | list) -> list[dict]:
    """Extrae lista de diccionarios de organización desde un payload plano."""
    if isinstance(contenido, list):
        return [x for x in contenido if isinstance(x, dict)]
    if isinstance(contenido, dict):
        if "organizaciones" in contenido and isinstance(contenido["organizaciones"], list):
            return [x for x in contenido["organizaciones"] if isinstance(x, dict)]
        if "id" in contenido and "nombre" in contenido:
            return [contenido]
    return []


def cargar_organizaciones_planas(data_dir: str, cargadas_por_id: dict[str, dict]) -> None:
    """Soporte para archivos consolidados/planos legacy."""
    pattern = os.path.join(data_dir, "**", "*.yml")
    archivos = glob.glob(pattern, recursive=True)
    pattern_yaml = os.path.join(data_dir, "**", "*.yaml")
    archivos.extend(glob.glob(pattern_yaml, recursive=True))

    archivos_submodulares = {
        "planta.yml",
        "planta.yaml",
        "unifilar.yml",
        "unifilar.yaml",
        "layout.yml",
        "layout.yaml",
        "organizacion.yml",
        "organizacion.yaml",
    }

    for filepath in set(archivos):
        basename = os.path.basename(filepath).lower()
        if basename in archivos_submodulares:
            continue

        content = cargar_yaml_seguro(filepath)
        if not content:
            continue

        for item in _extraer_items_organizaciones(content):
            item_id = str(item.get("id"))
            if item_id and item_id not in cargadas_por_id:
                cargadas_por_id[item_id] = item


def _parsear_organizaciones_completas(data_dir: str) -> list[dict]:
    cargadas_por_id = cargar_organizaciones_modulares(data_dir)
    cargar_organizaciones_planas(data_dir, cargadas_por_id)
    return list(cargadas_por_id.values())


def cargar_organizaciones_completas(data_dir: str) -> list[dict]:
    """Carga organizaciones combinando estructura modular y archivos planos. Cacheado por mtime."""
    return _cargar_con_cache("organizaciones", data_dir, _parsear_organizaciones_completas)


def cargar_facturas_distribuidora(data_dir: str) -> list[dict]:
    """Carga el histórico de facturas de la distribuidora (`{data_dir}/facturas_distribuidora.yml`).

    Archivo único, sin merge modular/plano: no hay necesidad, es un solo documento por repo.
    Cacheado por mtime.
    """
    return _cargar_con_cache("facturas", data_dir, _parsear_facturas_distribuidora)


def _parsear_facturas_distribuidora(data_dir: str) -> list[dict]:
    contenido = cargar_yaml_seguro(os.path.join(data_dir, "facturas_distribuidora.yml"))
    if isinstance(contenido, dict) and isinstance(contenido.get("facturas"), list):
        return [x for x in contenido["facturas"] if isinstance(x, dict)]
    return []
