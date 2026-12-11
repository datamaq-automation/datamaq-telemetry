"""tests/unit/test_get_sin_cuerpo.py — Ningún GET acepta cuerpo: un `Annotated[..., Depends()] | None` hace que FastAPI pierda la dependencia."""

from src.infrastructure.fastapi.server import create_app


def test_ninguna_ruta_get_acepta_cuerpo():
    paths = create_app().openapi()["paths"]

    con_cuerpo = sorted(ruta for ruta, operaciones in paths.items() if "requestBody" in operaciones.get("get", {}))

    assert con_cuerpo == []
