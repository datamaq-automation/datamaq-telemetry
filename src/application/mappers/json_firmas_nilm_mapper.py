"""src/application/mappers/json_firmas_nilm_mapper.py — Serializa el catálogo `--firmas` de datamaq-ml.

Lista de objetos JSON con las claves exactas del DTO (orden de declaración). Nunca escribe `[]`:
un catálogo vacío lo impide el caso de uso antes de llegar acá.
"""

import json
from collections.abc import Iterable

from src.application.dtos.firmas_nilm_dto import FirmaNilmExportadaDTO


def formatear_catalogo_firmas(firmas: Iterable[FirmaNilmExportadaDTO]) -> str:
    lista = [firma.model_dump() for firma in firmas]
    return json.dumps(lista, ensure_ascii=False, indent=2) + "\n"
